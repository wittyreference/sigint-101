# ABOUTME: Tests deploy/provision.sh in a throwaway HOME with stubs on PATH, so nothing changes
# ABOUTME: on the host: missing or old Node warns and continues (or reports pending under --check).

import os
import re
import shutil
import signal
import stat
import subprocess
from pathlib import Path

import pytest

from sigint101.power import load_power_config

pytestmark = pytest.mark.slow

REPO = Path(__file__).resolve().parent.parent
PROVISION = REPO / "deploy" / "provision.sh"
PRE_OPT_IN_PROVISION = REPO / "tests" / "fixtures" / "kiosk" / "provision-41ce16c.sh"
BASH = shutil.which("bash")

# Standard read-only utilities provision.sh calls; linked by name so /usr/bin (and real node)
# never enters the test PATH.
CORE_UTILS = (
    "awk", "basename", "cat", "cut", "date", "dirname", "grep", "mkdir", "paste",
    "readlink", "rm", "sha256sum", "sleep", "sort", "timeout",
    # provision.sh and install.sh take the shared admission lock with flock and enforce 0700 (C86).
    "flock", "chmod", "ls",
)


def _stub(path: Path, body: str) -> None:
    """An executable bash script using bash's absolute path (test PATH excludes /usr/bin)."""
    path.write_text(f"#!{BASH}\n{body}\n", encoding="utf-8")
    path.chmod(0o755)


class ProvisionBox:
    """Throwaway HOME and stub-only PATH for running deploy/provision.sh end to end safely."""

    def __init__(self, tmp_path: Path):
        self.home = tmp_path / "home"
        # The box's own /usr/local, /etc and so on: what install.sh would have installed.
        self.root = tmp_path / "root"
        self.bin = tmp_path / "bin"
        self.log = tmp_path / "calls.log"
        self.home.mkdir()
        self.bin.mkdir()
        self.log.touch()

        for tool in CORE_UTILS:
            found = shutil.which(tool)
            assert found, f"host lacks {tool}, needed to run deploy/provision.sh in tests"
            (self.bin / tool).symlink_to(found)
        # cmp is how --check compares what install.sh installed. Every system path it is given
        # (anything outside this box) is read from the box's fake root, never from the host.
        real_cmp = shutil.which("cmp")
        assert real_cmp, "host lacks cmp, needed to run deploy/provision.sh in tests"
        _stub(self.bin / "cmp",
              'args=()\n'
              'for a in "$@"; do\n'
              '  case "$a" in\n'
              f'    "{tmp_path}"/*) args+=("$a") ;;\n'
              f'    /*) args+=("{self.root}$a") ;;\n'
              '    *) args+=("$a") ;;\n'
              '  esac\n'
              'done\n'
              f'exec "{real_cmp}" "${{args[@]}}"')

        # Fake checkout at ~/sigint-101 so step_course, step_venv and step_kiosk stay local.
        course = self.home / "sigint-101"
        (course / ".git").mkdir(parents=True)
        (course / "requirements.txt").write_text("pytest\n", encoding="utf-8")
        venv_bin = course / ".venv" / "bin"
        venv_bin.mkdir(parents=True)
        _stub(venv_bin / "python", f'echo "venv-python $*" >> "{self.log}"\nexit 0')
        _stub(course / "bootstrap.sh", f'echo "bootstrap $*" >> "{self.log}"\nexit 0')
        (course / "deploy").mkdir()
        _stub(
            course / "deploy" / "install.sh",
            'if [ "${1:-}" = "--handoff-version" ] && [ "$#" -eq 1 ]; then\n'
            '  printf \'sigint101-install-handoff-v1\\n\'\n'
            '  exit 0\n'
            'fi\n'
            f'echo "install.sh $*" >> "{self.log}"\n'
            'exit 0',
        )

        # System boundary stubs.
        _stub(self.bin / "id",
              'case "$1" in\n'
              '  -u) echo 1000 ;;\n'
              '  -un) echo learner ;;\n'
              '  -nG) echo "learner dialout plugdev" ;;\n'
              '  *) echo learner ;;\n'
              'esac')
        _stub(self.bin / "uname", 'echo aarch64')
        # write_root_file pipes configuration into sudo tee. Drain it like tee would,
        # so the producer can finish even if the stub starts first.
        _stub(self.bin / "sudo",
              f'echo "sudo $*" >> "{self.log}"\n'
              'if [ "$1" = tee ]; then exec cat >/dev/null; fi\n'
              'exit 0')
        _stub(self.bin / "systemctl",
              f'echo "systemctl $*" >> "{self.log}"\n'
              'if [ "$1" = "get-default" ]; then echo graphical.target; fi\n'
              'exit 0')
        _stub(self.bin / "raspi-config", f'echo "raspi-config $*" >> "{self.log}"\nexit 0')
        _stub(self.bin / "dpkg-query", 'echo ii')
        _stub(self.bin / "git",
              f'echo "git $*" >> "{self.log}"\n'
              'case "$*" in\n'
              '  *"remote get-url"*) echo "https://github.com/wittyreference/sigint-101" ;;\n'
              '  *"rev-parse --abbrev-ref"*) echo main ;;\n'
              '  *"rev-parse HEAD"*) echo 1234567890abcdef ;;\n'
              '  *"ls-remote"*) printf "1234567890abcdef\\trefs/heads/main\\n" ;;\n'
              '  *"status --porcelain"*) ;;\n'
              '  *"config --global"*) ;;\n'
              'esac\n'
              'exit 0')
        for tool in ("dump1090-fa", "acarsdec", "redsea", "rtl_ais"):
            _stub(self.bin / tool, 'exit 0')
        _stub(self.bin / "rtl_ais-sigint101", 'echo sigint101-ais-udp-v1')
        _stub(self.bin / "getcap", 'echo "/usr/bin/tcpdump cap_net_admin,cap_net_raw=eip"')
        _stub(self.bin / "fc-list", 'echo "DejaVu Sans Mono"')
        _stub(self.bin / "vcgencmd", 'exit 0')
        _stub(self.bin / "lsusb", 'echo "Bus 001 Device 002: ID 0bda:2838 Realtek"')
        _stub(self.bin / "nmcli", 'exit 0')

        # The box's own runtime dir: install.sh, when a test runs it for real, keeps its lock
        # there and looks for the watchdog's there, never in the host's /run/user.
        runtime = tmp_path / "runtime"
        runtime.mkdir()
        self.env = {
            "PATH": str(self.bin),
            "HOME": str(self.home),
            "USER": "learner",
            "LANG": "C.UTF-8",
            "XDG_RUNTIME_DIR": str(runtime),
        }

    def set_node(self, version: str) -> None:
        _stub(self.bin / "node", f'echo "{version}"')

    def set_node_script(self, body: str) -> None:
        _stub(self.bin / "node", body)

    def set_mesh(self, region, preset, use_preset=True, *, tx_power=8, tx_enabled=False,
                 active=True, writable=True, tx_writable=True, show_tx_enabled=True,
                 profile_status=0, read_lag=False, restart=None):
        """Stub the local meshtasticd service and its CLI's LoRa preference read/write."""
        state = self.home / "mesh-state"
        state.write_text(f"{region} {preset} {use_preset} {tx_power} {tx_enabled}\n",
                         encoding="utf-8")
        _stub(self.bin / "systemctl",
              f'echo "systemctl $*" >> "{self.log}"\n'
              'if [ "$1" = "get-default" ]; then echo graphical.target; fi\n'
              f'if [[ "$*" == "--quiet is-active meshtasticd" ]]; then exit {int(not active)}; fi\n'
              'exit 0')
        cli = self.home / "sigint-101" / ".venv" / "bin" / "meshtastic"
        get_profile = "--get lora.region --get lora.modem_preset --get lora.use_preset"
        set_profile = ("--set lora.region US --set lora.modem_preset LONG_TURBO "
                       "--set lora.use_preset true")
        _stub(cli,
              f'echo "meshtastic $*" >> "{self.log}"\n'
              '[[ "$1 $2" == "--host 127.0.0.1" ]] || exit 1\n'
              'shift 2\n'
              'if [[ "$1" == "--timeout" ]]; then shift 2; fi\n'
              f'restart_boundary="{state}.restart-at"\n'
              'restart_daemon() {\n'
              '  echo "$(( $(date +%s%3N) + 3500 ))" > "$restart_boundary"\n'
              '}\n'
              'if [ -f "$restart_boundary" ]; then\n'
              '  read -r down_until < "$restart_boundary"\n'
              '  if (( $(date +%s%3N) < down_until )); then exit 1; fi\n'
              'fi\n'
              f'read -r region preset use power enabled < "{state}"\n'
              'status=0\n'
              f'out="{state}"\n'
              'case "$*" in\n'
              f'  "{get_profile}"|"{get_profile} --get lora.tx_power"'
              f'|"{get_profile} --get lora.tx_power --get lora.tx_enabled")\n'
              '    printf "Connected to radio\\nlora.region: %s\\nlora.modem_preset: %s\\n'
              'lora.use_preset: %s\\n" "$region" "$preset" "$use"\n'
              '    if [[ "$*" == *" --get lora.tx_power"* ]]; then '
              'printf "lora.tx_power: %s\\n" "$power"; fi\n'
              f'    if [[ "{int(show_tx_enabled)}" == 1 && "$*" == *" --get lora.tx_enabled" ]]; '
              'then printf "lora.tx_enabled: %s\\n" "$enabled"; fi\n'
              # The first connection can read the old config while the write is in flight.
              f'    if [ -f "{state}.pending" ]; then '
              f'cat "{state}.pending" > "{state}"; rm "{state}.pending"; fi\n'
              '    echo "Completed getting preferences"; exit 0 ;;\n'
              f'  "{set_profile}"|"{set_profile} --set lora.tx_power "*)\n'
              # Firmware enables TX when a region is set for the first time.
              '    if [[ "$region" == 0 ]]; then enabled=True; fi\n'
              '    region=1; preset=9; use=True\n'
              f'    status={profile_status}\n'
              '    if [ "$#" -eq 12 ]; then power="${12}"; fi\n'
              f'    if [[ "{restart}" == after-region ]]; then restart_daemon; fi ;;\n'
              '  "--set lora.tx_power "*) power="$3" ;;\n'
              '  "--set lora.tx_enabled false")\n'
              f'    if [[ "{restart}" == lost-restore && ! -f "$restart_boundary" ]]; then\n'
              '      restart_daemon\n'
              '      exit 0\n'
              '    fi\n'
              f'    if [[ "{int(tx_writable)}" == 1 ]]; then enabled=False; fi ;;\n'
              '  *) exit 1 ;;\n'
              'esac\n'
              f'if [ "{int(read_lag)}" = 1 ]; then out="{state}.pending"; fi\n'
              f'if [ "{int(writable)}" = 1 ]; then '
              'echo "$region $preset $use $power $enabled" > "$out"; fi\n'
              'exit "$status"')
        return state

    def run(self, *args: str, script=PROVISION, timeout: int = 30) -> subprocess.CompletedProcess:
        return subprocess.run([BASH, str(script), *args], env=self.env,
                              capture_output=True, text=True, timeout=timeout)

    def calls(self) -> str:
        return self.log.read_text(encoding="utf-8")


@pytest.fixture
def box(tmp_path):
    assert BASH, "bash is needed to run deploy/provision.sh"
    return ProvisionBox(tmp_path)


@pytest.fixture
def tcpdump_install(box):
    """Run provision against the box's tcpdump and its package and account state."""
    binary = box.bin / "tcpdump"
    _stub(binary, "exit 0")
    script = box.home / "sigint-101" / "deploy" / "provision.sh"
    script.write_text(
        PROVISION.read_text(encoding="utf-8").replace("/usr/bin/tcpdump", str(binary)),
        encoding="utf-8",
    )

    def configure(*, group_exists=False, member=False, override=None, caps=True):
        group_reply = 'echo "sigint101-capture:x:990:"' if group_exists else "exit 2"
        _stub(box.bin / "getent",
              '[[ $# == 2 && "$1" == group && "$2" == sigint101-capture ]] || exit 2\n'
              f'{group_reply}')
        groups = "learner dialout plugdev"
        if member:
            groups += " sigint101-capture"
        _stub(box.bin / "id",
              'case "$1" in\n'
              '  -u) echo 1000 ;;\n'
              '  -un) echo learner ;;\n'
              f'  -nG) [[ $# == 2 && "$2" == learner ]] || exit 1; echo "{groups}" ;;\n'
              '  *) echo learner ;;\n'
              'esac')
        override_reply = f'echo "{override} {binary}"' if override else "exit 1"
        _stub(box.bin / "dpkg-statoverride",
              f'echo "dpkg-statoverride $*" >> "{box.log}"\n'
              f'[[ $# == 2 && "$1" == --list && "$2" == "{binary}" ]] || exit 1\n'
              f'{override_reply}')
        _stub(box.bin / "getcap", 'echo "$1 cap_net_admin,cap_net_raw=eip"' if caps else "exit 0")
        return script, binary

    return configure


def _tcpdump_calls(box):
    prefixes = ("sudo groupadd ", "sudo usermod ", "dpkg-statoverride ",
                "sudo dpkg-statoverride ", "sudo setcap ")
    return [line for line in box.calls().splitlines() if line.startswith(prefixes)]


def _tcpdump_changes(binary):
    return (
        "create system group sigint101-capture",
        "add learner to sigint101-capture (takes effect at the next login)",
        f"make {binary} root:sigint101-capture 0750 (dpkg-statoverride)",
        f"setcap cap_net_raw,cap_net_admin+eip {binary}",
    )


def _assert_tcpdump_setup(box, result, binary):
    assert result.returncode == 0, result.stdout + result.stderr
    # Setting the owner clears capabilities, so the override must precede setcap.
    assert _tcpdump_calls(box) == [
        "sudo groupadd --system sigint101-capture",
        "sudo usermod -aG sigint101-capture learner",
        f"dpkg-statoverride --list {binary}",
        f"sudo dpkg-statoverride --update --add root sigint101-capture 0750 {binary}",
        f"sudo setcap cap_net_raw,cap_net_admin+eip {binary}",
    ]
    for change in _tcpdump_changes(binary):
        assert f"  did    {change}" in result.stdout.splitlines()


def test_tcpdump_caps_moves_a_box_with_caps_to_the_capture_group(box, tcpdump_install):
    script, binary = tcpdump_install()
    _assert_tcpdump_setup(box, box.run(script=script), binary)


def test_tcpdump_caps_on_a_fresh_box_sets_caps_after_the_override(box, tcpdump_install):
    script, binary = tcpdump_install(caps=False)
    _assert_tcpdump_setup(box, box.run(script=script), binary)


def test_tcpdump_caps_changes_nothing_when_already_in_place(box, tcpdump_install):
    for mode in ("750", "0750"):
        script, binary = tcpdump_install(
            group_exists=True, member=True, override=f"root sigint101-capture {mode}",
        )
        result = box.run(script=script)
        assert result.returncode == 0, result.stdout + result.stderr
        for message in (
            "group sigint101-capture exists",
            "learner is in sigint101-capture",
            f"{binary} is root:sigint101-capture 0750 (dpkg-statoverride)",
            f"{binary} has cap_net_raw,cap_net_admin+eip",
        ):
            assert f"  ok     {message}" in result.stdout.splitlines()
    assert _tcpdump_calls(box) == [f"dpkg-statoverride --list {binary}"] * 2


def test_tcpdump_caps_check_reports_pending_changes_and_runs_no_sudo(box, tcpdump_install):
    script, binary = tcpdump_install()
    result = box.run("--check", script=script)
    assert result.returncode == 0, result.stdout + result.stderr
    for change in _tcpdump_changes(binary):
        assert f"  would  {change}" in result.stdout.splitlines()
    assert _tcpdump_calls(box) == [f"dpkg-statoverride --list {binary}"]
    assert not any(line.startswith("sudo ") for line in box.calls().splitlines())


def test_tcpdump_caps_warns_and_leaves_a_different_override(box, tcpdump_install):
    script, binary = tcpdump_install(override="root root 755")
    result = box.run(script=script)
    assert result.returncode == 0, result.stdout + result.stderr
    assert any(
        line.startswith("  WARN   ") and str(binary) in line and "dpkg-statoverride" in line
        for line in result.stdout.splitlines()
    ), result.stdout
    assert _tcpdump_calls(box) == [
        "sudo groupadd --system sigint101-capture",
        "sudo usermod -aG sigint101-capture learner",
        f"dpkg-statoverride --list {binary}",
    ]


@pytest.fixture
def ais_install(box):
    """Redirect only installation paths and replace build commands at their boundaries."""
    course = box.home / "sigint-101"
    deploy = course / "deploy"
    stamp_dir = box.home / "build-stamps"
    stock = box.bin / "rtl_ais"
    companion = box.bin / "rtl_ais-sigint101"
    companion.unlink()
    stamp_dir.mkdir()
    stock_stamp = stamp_dir / "rtl_ais"
    stock_stamp.write_text(
        "https://github.com/dgiardini/rtl-ais@d84764bd20d93de68d3275e4914f897adfb353cc\n",
        encoding="utf-8",
    )
    text = PROVISION.read_text(encoding="utf-8").replace(
        "/usr/local/share/sigint101/builds", str(stamp_dir),
    ).replace("/usr/local/bin/rtl_ais-sigint101", str(companion))
    script = deploy / "provision.sh"
    script.write_text(text, encoding="utf-8")
    patch = deploy / "patches" / "rtl-ais-companion.patch"
    patch.parent.mkdir()
    patch.write_text("patch revision one\n", encoding="utf-8")

    _stub(box.bin / "nproc", "echo 2")
    _stub(box.bin / "patch",
          f'echo "patch $*" >> "{box.log}"\n'
          '[[ "${FAIL_PATCH:-0}" != 1 ]]')
    _stub(box.bin / "make",
          f'echo "make $*" >> "{box.log}"\n'
          '[[ "$*" != *install* ]] || exit 1\n'
          f'printf "%s\\n" "#!{BASH}" "echo ${{CAPABILITY:-sigint101-ais-udp-v1}}" > rtl_ais\n'
          'chmod +x rtl_ais')
    for tool in ("bash", "cp", "touch"):
        (box.bin / tool).symlink_to(shutil.which(tool))
    _stub(box.bin / "sudo",
          f'echo "sudo $*" >> "{box.log}"\n'
          'case "$1" in\n'
          f'  tee) if [[ "$2" == "{stamp_dir}/{companion.name}" && '
          '"${FAIL_AIS_STAMP:-0}" == 1 ]]; then\n'
          '      cat >/dev/null; exit 1; fi\n'
          f'    if [[ "$2" == "{stamp_dir}/"* ]]; then cat >"$2"; else cat >/dev/null; fi ;;\n'
          f'  install) if [[ "${{@: -1}}" == "{companion}" ]]; then\n'
          f'    cp rtl_ais "{companion}"; fi ;;\n'
          f'  touch|rm) if [[ "${{@: -1}}" == "{stamp_dir}/{companion.name}.pending" ]]; then\n'
          '    exec "$@"; fi ;;\n'
          '  make) exit 1 ;;\n'
          'esac\n'
          'exit 0')
    _stub(course / ".venv/bin/python", f'echo "venv-python $*" >> "{box.log}"')
    return script, patch, stock, stock_stamp, companion, stamp_dir / companion.name


def test_provision_builds_and_checks_the_ais_companion(box, ais_install):
    script, patch, stock, stock_stamp, companion, stamp = ais_install
    original = (stock.read_bytes(), stock_stamp.read_bytes())
    check = box.run("--check", script=script)
    assert check.returncode == 0, check.stdout + check.stderr
    assert "would  build rtl_ais-sigint101" in check.stdout
    assert not companion.exists() and not stamp.exists()
    assert "patch " not in box.calls()

    apply = box.run(script=script)
    assert apply.returncode == 0, apply.stdout + apply.stderr
    assert "built rtl_ais-sigint101" in apply.stdout
    assert "test_rtl_ais_native.py" in box.calls()
    assert companion.is_file() and stamp.is_file()
    assert (stock.read_bytes(), stock_stamp.read_bytes()) == original
    assert "sudo make install" not in box.calls()
    old_stamp = stamp.read_text(encoding="utf-8")

    check = box.run("--check", script=script)
    assert "would  build rtl_ais-sigint101" not in check.stdout
    assert "rtl_ais-sigint101:" in check.stdout
    assert box.run(script=script).returncode == 0
    assert box.calls().count("patch ") == 1

    patch.write_text("patch revision two\n", encoding="utf-8")
    rebuilt = box.run(script=script)
    assert rebuilt.returncode == 0, rebuilt.stdout + rebuilt.stderr
    assert box.calls().count("patch ") == 2
    assert stamp.read_text(encoding="utf-8") != old_stamp


@pytest.mark.parametrize("failure", [{"FAIL_PATCH": "1"}, {"CAPABILITY": "wrong-version"}])
def test_provision_ais_build_failure_does_not_stamp(box, ais_install, failure):
    script, _, _, _, companion, stamp = ais_install
    box.env.update(failure)
    result = box.run(script=script)
    assert result.returncode != 0, result.stdout + result.stderr
    assert not companion.exists() and not stamp.exists()


def test_provision_retries_an_ais_install_interrupted_before_stamping(box, ais_install):
    script, patch, _, _, companion, stamp = ais_install
    box.env["FAIL_AIS_STAMP"] = "1"
    interrupted = box.run(script=script)
    assert interrupted.returncode != 0, interrupted.stdout + interrupted.stderr
    assert companion.is_file() and not stamp.exists()

    check = box.run("--check", script=script)
    assert "would  build rtl_ais-sigint101" in check.stdout
    assert "unmanaged" not in check.stdout and not stamp.exists()

    del box.env["FAIL_AIS_STAMP"]
    patch.write_text("patch revision two\n", encoding="utf-8")
    retried = box.run(script=script)
    assert retried.returncode == 0, retried.stdout + retried.stderr
    assert "built rtl_ais-sigint101" in retried.stdout
    assert stamp.is_file() and not stamp.with_suffix(".pending").exists()
    assert box.calls().count("patch ") == 2


def test_provision_refuses_an_incompatible_unmanaged_companion(box, ais_install):
    script, _, _, _, companion, stamp = ais_install
    _stub(companion, "echo wrong-version")
    before = companion.read_bytes()
    checked = box.run("--check", script=script)
    assert "incompatible" in checked.stdout and "rtl_ais-sigint101" in checked.stdout
    applied = box.run(script=script)
    assert applied.returncode != 0 and "rtl_ais-sigint101" in applied.stderr
    assert companion.read_bytes() == before and not stamp.exists()
    assert "patch " not in box.calls()


def test_existing_provision_run_installs_companion_after_fast_forward(box, ais_install):
    script, _, _, _, companion, stamp = ais_install
    deploy = script.parent
    legacy = box.home / "provision-before-update.sh"
    legacy.write_text(script.read_text(encoding="utf-8").replace(
        "\n  ensure_ais_companion\n", "\n"), encoding="utf-8")
    # The legacy process keeps its parsed build recipes, then invokes install.sh
    # from the updated checkout because its installed server unit differs.
    install = deploy / "install.sh"
    updated = deploy / "install-after-update.sh"
    shutil.copyfile(PROVISION.with_name("install.sh"), updated)
    updated.chmod(0o755)
    for folder in ("desktop", "kiosk"):
        (deploy / folder).mkdir()
    (deploy / "desktop/apply-theme.sh").write_text("exit 0\n", encoding="utf-8")
    _stub(box.bin / "install", "exit 0")
    git = box.bin / "git"
    original_git = git.read_text(encoding="utf-8")
    git.write_text(original_git.replace('case "$*" in\n',
        'case "$*" in\n'
        f'  *"pull --ff-only"*) cp "{updated}" "{install}"; chmod +x "{install}" ;;\n'
        '  *"ls-remote"*) printf "updated\\trefs/heads/main\\n" ;;\n', 1), encoding="utf-8")
    result = box.run(script=legacy)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "pull --ff-only" in box.calls()
    assert "built rtl_ais-sigint101" in result.stdout
    assert companion.is_file() and stamp.is_file()


@pytest.mark.parametrize(
    ("status_output", "status_rc", "pull", "message"),
    [
        pytest.param("", 0, True, "fast-forward only", id="clean"),
        pytest.param(" M requirements.txt", 0, False,
                     "checkout has local edits; not updating it", id="dirty"),
        pytest.param("", 128, False,
                     "checkout status could not be read (git status exited 128)",
                     id="failed-empty"),
        pytest.param(" M requirements.txt", 73, False,
                     "checkout status could not be read (git status exited 73)",
                     id="failed-partial"),
    ],
)
def test_course_update_uses_checkout_status_result(box, status_output, status_rc, pull, message):
    # Advertise a newer revision so a clean read would trigger a pull.
    box.env.update(FIXTURE_STATUS_OUTPUT=status_output, FIXTURE_STATUS_RC=str(status_rc))
    git = box.bin / "git"
    git.write_text(git.read_text(encoding="utf-8").replace(
        'case "$*" in\n',
        'case "$*" in\n'
        '  *"status --porcelain"*) printf "%s" "$FIXTURE_STATUS_OUTPUT"; '
        'exit "$FIXTURE_STATUS_RC" ;;\n'
        '  *"ls-remote"*) printf "fedcba0987654321\\trefs/heads/main\\n" ;;\n',
        1,
    ), encoding="utf-8")

    result = box.run()
    assert result.returncode == 0, result.stdout + result.stderr
    calls = box.calls()
    assert f'git --no-optional-locks -C {box.home / "sigint-101"} status ' in calls
    assert ("pull --ff-only" in calls) == pull
    assert ("git ls-remote" in calls) == pull
    assert message in result.stdout
    if status_rc:
        assert "checkout has local edits" not in result.stdout


def _node_section(stdout: str) -> list[str]:
    """Return the output lines emitted inside step_node."""
    found = re.search(r"^==> Node\.js[^\n]*\n(.*?)(?=^==> |\Z)", stdout, re.MULTILINE | re.DOTALL)
    assert found, f"no Node.js section in output:\n{stdout}"
    return [line for line in found.group(1).splitlines() if line.strip()]


def _pending_count(stdout: str) -> int:
    match = re.search(r"^check: (\d+) change\(s\) pending,", stdout, re.MULTILINE)
    assert match, f"no check summary line in output:\n{stdout}"
    return int(match.group(1))


def test_sudo_tee_stub_drains_its_input_without_writing_a_file(box):
    # Keep a copy of the read end to check what tee left behind. Put the bytes in the
    # pipe before launching it so this check needs no scheduling or timeout assumptions.
    read_fd, write_fd = os.pipe()
    target = box.home / "root.conf"
    with os.fdopen(read_fd, "rb") as source:
        with os.fdopen(write_fd, "wb") as sink:
            sink.write(b"provision config\n")
        result = subprocess.run([str(box.bin / "sudo"), "tee", str(target)], stdin=source,
                                env=box.env, capture_output=True, timeout=30)
        assert result.returncode == 0, result.stderr
        assert source.read() == b"", "the tee stub exited without draining the provision pipe"
    assert not target.exists()


def test_missing_node_warns_and_provisioning_continues(box):
    result = box.run()
    assert result.returncode == 0, result.stdout + result.stderr
    lines = _node_section(result.stdout)
    assert len(lines) == 1, lines
    line = lines[0]
    assert line.startswith("  WARN   "), line
    assert "node" in line.lower() and "20.11" in line, line
    assert "panel tests" in line.lower(), line
    assert "install.sh" in box.calls(), "provisioning did not continue past step_node"


def test_missing_node_under_check_is_reported_as_pending_without_failing(box):
    missing = box.run("--check")
    assert missing.returncode == 0, missing.stdout + missing.stderr
    lines = _node_section(missing.stdout)
    assert len(lines) == 1, lines
    line = lines[0]
    assert line.startswith("  would  "), line
    assert "node" in line.lower() and "20.11" in line, line
    assert "panel tests" in line.lower(), line

    box.set_node("v22.0.0")
    present = box.run("--check")
    assert present.returncode == 0, present.stdout + present.stderr
    assert _pending_count(missing.stdout) == _pending_count(present.stdout) + 1


@pytest.mark.parametrize("version", ["v18.19.0", "v20.10.0", "v20.10.9", "v21.0.0", "v21.1.9"])
def test_old_node_warns_and_provisioning_continues(box, version):
    box.set_node(version)
    result = box.run()
    assert result.returncode == 0, result.stdout + result.stderr
    lines = _node_section(result.stdout)
    assert len(lines) == 1, lines
    line = lines[0]
    assert line.startswith("  WARN   "), line
    assert version in line and "20.11" in line, line
    assert "panel tests" in line.lower(), line
    assert "install.sh" in box.calls(), "provisioning did not continue past step_node"


@pytest.mark.parametrize("version", ["v18.19.0", "v20.10.0", "v20.10.9", "v21.0.0", "v21.1.9"])
def test_old_node_under_check_is_reported_as_pending_without_failing(box, version):
    box.set_node(version)
    result = box.run("--check")
    assert result.returncode == 0, result.stdout + result.stderr
    lines = _node_section(result.stdout)
    assert len(lines) == 1, lines
    line = lines[0]
    assert line.startswith("  would  "), line
    assert version in line and "20.11" in line, line
    assert "panel tests" in line.lower(), line


@pytest.mark.parametrize("body", [
    'echo "not-a-version"; exit 0',
    'echo "broken" >&2; exit 1',
], ids=["unreadable", "nonzero"])
@pytest.mark.parametrize("args, prefix", [
    ((), "  WARN   "),
    (("--check",), "  would  "),
], ids=["apply", "check"])
def test_broken_node_version_warns_or_reports_pending_without_failing(box, body, args, prefix):
    box.set_node_script(body)
    result = box.run(*args)
    assert result.returncode == 0, result.stdout + result.stderr
    lines = _node_section(result.stdout)
    assert len(lines) == 1, lines
    assert lines[0].startswith(prefix) and "20.11" in lines[0], lines[0]
    assert "panel tests" in lines[0].lower(), lines[0]


@pytest.mark.parametrize("version", ["v20.11.0", "v20.18.1", "v21.2.0", "v22.0.0", "v24.0.0-rc.1"])
def test_supported_node_passes_and_provision_runs_to_completion(box, version):
    box.set_node(version)
    result = box.run("--check")
    assert result.returncode == 0, result.stdout + result.stderr
    lines = _node_section(result.stdout)
    assert len(lines) == 1, lines
    assert lines[0].startswith(f"  ok     node {version}"), lines[0]


@pytest.mark.parametrize("version", [None, "v18.19.0", "v22.0.0"],
                         ids=["missing", "old", "supported"])
def test_provision_node_check_is_idempotent_across_two_runs(box, version):
    if version is not None:
        box.set_node(version)
    first = box.run()
    second = box.run()
    assert first.returncode == 0, first.stdout + first.stderr
    assert second.returncode == 0, second.stdout + second.stderr
    assert _node_section(first.stdout) == _node_section(second.stdout)


# What install.sh installs, as (checkout copy under deploy/, installed path). A path under ~ is
# the box's own HOME; an absolute one lives under the box's fake system root.
INSTALLED = (
    ("kiosk/sigint101.service", "~/.config/systemd/user/sigint101.service"),
    ("kiosk/start-kiosk.sh", "/usr/local/bin/sigint101-course"),
    ("kiosk/sigint101.desktop", "/usr/local/share/applications/sigint101.desktop"),
    ("kiosk/sigint101.svg", "/usr/local/share/icons/hicolor/scalable/apps/sigint101.svg"),
    ("kiosk/sigint101-autostart.desktop", "~/.config/autostart/sigint101.desktop"),
    ("kiosk/sigint101-link.desktop", "~/Desktop/sigint101.desktop"),
    ("system/journald-sigint101.conf", "/etc/systemd/journald.conf.d/50-sigint101.conf"),
)


def _install_tree(box, differ=()):
    """Put the checkout's install.sh pieces in the fake checkout and an installed copy of each in
    the box: identical, unless its checkout name is in `differ`."""
    for src, dest in INSTALLED:
        body = (REPO / "deploy" / src).read_bytes()
        checkout = box.home / "sigint-101" / "deploy" / src
        checkout.parent.mkdir(parents=True, exist_ok=True)
        checkout.write_bytes(body)
        installed = (box.home / dest[2:]) if dest.startswith("~/") else box.root / dest[1:]
        installed.parent.mkdir(parents=True, exist_ok=True)
        installed.write_bytes(body + b"# an older copy\n" if src in differ else body)


def _install_line(result):
    assert result.returncode == 0, result.stdout + result.stderr
    lines = [ln for ln in result.stdout.splitlines() if "deploy/install.sh" in ln]
    assert len(lines) == 2, lines  # the step heading and its one verdict
    return lines[1]


@pytest.mark.parametrize("others", ["none-installed", "others-match", "others-differ"])
def test_check_reports_an_installed_course_launcher_that_differs_from_the_checkout(box, others):
    """A box keeps running its installed launcher until install.sh copies the new one over, so a
    launcher fix (the full-panel window bounds) reaches the panel only if --check flags it. It
    reads the box's installed tree, never the host's, whatever else that tree holds."""
    if others == "none-installed":
        kiosk = box.home / "sigint-101" / "deploy" / "kiosk"
        kiosk.mkdir()
        (kiosk / "start-kiosk.sh").write_text((REPO / "deploy" / "kiosk" / "start-kiosk.sh")
                                              .read_text(encoding="utf-8"), encoding="utf-8")
    else:
        rest = {src for src, _ in INSTALLED} if others == "others-differ" else set()
        _install_tree(box, differ=rest | {"kiosk/start-kiosk.sh"})
    result = box.run("--check")
    [line] = [ln for ln in result.stdout.splitlines() if "run deploy/install.sh" in ln]
    assert line.startswith("  would  "), line
    assert "course launcher" in line, line
    assert "install.sh" not in box.calls(), "--check ran install.sh"


def test_check_does_not_flag_an_installed_course_launcher_that_matches_the_checkout(box):
    """The other half of the claim: a launcher that matches is not reported, even when the host
    the suite runs on has none installed, or an older one."""
    _install_tree(box, differ={"kiosk/sigint101.svg"})
    line = _install_line(box.run("--check"))
    assert "course launcher" not in line, line
    assert "icon" in line, line


@pytest.mark.parametrize("region,preset,use_preset,tx_enabled", [(0, 0, False, False),
                                                                 (1, 0, True, True)])
def test_provision_sets_us_long_turbo_and_power_and_preserves_tx_enabled(
        box, region, preset, use_preset, tx_enabled):
    state = box.set_mesh(region, preset, use_preset, tx_power=30, tx_enabled=tx_enabled)
    checked = box.run("--check", "--configure-lora")
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert state.read_text() == f"{region} {preset} {use_preset} 30 {tx_enabled}\n"
    assert "--set lora." not in box.calls()
    first = box.run("--configure-lora")
    assert first.returncode == 0, first.stdout + first.stderr
    assert state.read_text() == f"1 9 True 8 {tx_enabled}\n"
    mesh_calls = [line for line in box.calls().splitlines() if line.startswith("meshtastic ")]
    assert "--get lora.tx_enabled" in mesh_calls[1]
    assert "--set lora.region US" in mesh_calls[2]
    if region == 0 and not tx_enabled:
        assert "--get lora.tx_enabled" in mesh_calls[3]
        assert mesh_calls[4].endswith("--set lora.tx_enabled false")
        assert "--get lora.tx_enabled" in mesh_calls[5]
    else:
        assert "--set lora.tx_enabled" not in box.calls()
    second = box.run()
    assert second.returncode == 0, second.stdout + second.stderr
    assert box.calls().count("--set lora.region US --set lora.modem_preset LONG_TURBO "
                             "--set lora.use_preset true --set lora.tx_power 8") == 1
    assert box.calls().count("--set lora.tx_enabled false") == int(region == 0 and not tx_enabled)


def test_provision_requires_tx_enabled_readback_before_changing_region(box):
    state = box.set_mesh(0, 0, False, show_tx_enabled=False)
    result = box.run("--configure-lora")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "could not read LoRa settings" in result.stdout
    assert state.read_text() == "0 0 False 8 False\n"
    assert "--set lora." not in box.calls()


def test_provision_restores_tx_if_the_first_region_write_applied_but_reported_failure(box):
    state = box.set_mesh(0, 0, False, tx_power=30, profile_status=1)
    result = box.run("--configure-lora")
    assert result.returncode == 0, result.stdout + result.stderr
    assert state.read_text() == "1 9 True 8 False\n"
    assert "--set lora.tx_enabled false" in box.calls()


def test_provision_waits_for_region_write_before_restoring_tx(box):
    state = box.set_mesh(0, 0, False, tx_power=30, read_lag=True)
    result = box.run("--configure-lora")
    assert result.returncode == 0, result.stdout + result.stderr
    assert state.read_text() == "1 9 True 8 False\n"


@pytest.mark.parametrize("restart", ["after-region", "lost-restore"])
def test_provision_restores_transmit_across_daemon_restart(box, restart):
    state = box.set_mesh(0, 0, False, tx_power=30, restart=restart)
    result = box.run("--configure-lora", timeout=45)
    assert result.returncode == 0, result.stdout + result.stderr
    assert state.read_text() == "1 9 True 8 False\n"
    calls = box.calls()
    assert calls.count("--set lora.region") == 1
    assert calls.count("--set lora.tx_enabled false") >= (2 if restart == "lost-restore" else 1)
    marker = box.home / ".local/state/sigint101/meshtastic-defaults"
    assert marker.is_dir() and not marker.with_name(marker.name + "-tx-off-pending").exists()


@pytest.mark.parametrize("power", [0, 30])
def test_provision_caps_power_in_the_first_region_write(box, power):
    box.set_mesh(0, 0, False, tx_power=power)
    result = box.run("--configure-lora")
    assert result.returncode == 0, result.stdout + result.stderr
    [region_write] = [line for line in box.calls().splitlines() if "--set lora.region US" in line]
    assert region_write.endswith("--set lora.tx_power 8")


def test_check_previews_temporary_transmit_on_a_fresh_node_with_transmit_off(box):
    state = box.set_mesh(0, 0, False, tx_power=30)
    result = box.run("--check", "--configure-lora")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "firmware may briefly enable transmit when setting the region" in result.stdout
    assert "turn transmit back off" in result.stdout
    assert "restore local meshtasticd LoRa tx_enabled to false" not in result.stdout
    assert state.read_text() == "0 0 False 30 False\n"
    assert "--set lora." not in box.calls()


def test_provision_retries_unconfirmed_tx_restoration(box):
    state = box.set_mesh(0, 0, False, tx_writable=False)
    marker = box.home / ".local/state/sigint101/meshtastic-defaults"
    pending = marker.with_name(marker.name + "-tx-off-pending")
    first = box.run("--configure-lora", timeout=45)
    assert first.returncode != 0
    assert "could not confirm lora.tx_enabled False" in first.stderr
    assert "Transmit may be on now" in first.stderr
    assert "turn it back off" in first.stderr
    assert state.read_text() == "1 9 True 8 True\n"
    assert box.calls().count("--set lora.tx_enabled false") > 1
    assert not marker.exists() and pending.is_dir()

    # Another run must remember that the radio was off before the first region write.
    box.set_mesh(1, 9, tx_enabled=True)
    check_start = len(box.calls())
    checked = box.run("--check")
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert "transmit is on now" in checked.stdout
    assert "turn transmit back off" in checked.stdout
    assert state.read_text() == "1 9 True 8 True\n"
    assert pending.is_dir()
    assert "--set lora." not in box.calls()[check_start:]
    apply_start = len(box.calls())
    second = box.run()
    assert second.returncode == 0, second.stdout + second.stderr
    mesh_calls = [line for line in box.calls()[apply_start:].splitlines()
                  if line.startswith("meshtastic ")]
    before, restore, after = mesh_calls[0], mesh_calls[-2], mesh_calls[-1]
    assert "--get lora.tx_enabled" in before and "--get lora.tx_enabled" in after
    assert restore.endswith("--set lora.tx_enabled false")
    assert [line for line in mesh_calls if "--set lora." in line] == [restore]
    assert state.read_text() == "1 9 True 8 False\n"
    assert marker.is_dir() and not pending.exists()


@pytest.mark.parametrize("tx_enabled", [False, True], ids=["tx-off", "tx-on"])
def test_provision_keeps_pending_restore_while_region_is_unset(box, tx_enabled):
    state = box.set_mesh(0, 0, False, tx_power=0, tx_enabled=tx_enabled)
    marker = box.home / ".local/state/sigint101/meshtastic-defaults"
    pending = marker.with_name(marker.name + "-tx-off-pending")
    pending.mkdir(parents=True)

    checked = box.run("--check")
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert pending.is_dir()
    assert "--set lora." not in box.calls()

    applied = box.run(timeout=5)
    assert applied.returncode == 0, applied.stdout + applied.stderr
    assert "--set lora." not in box.calls()
    for result in (checked, applied):
        assert re.search(r"^  WARN   .*region is still UNSET.*restoration.*--configure-lora",
                         result.stdout, re.MULTILINE)
    assert state.read_text() == f"0 0 False 0 {tx_enabled}\n"
    assert pending.is_dir() and not marker.exists()


def test_routine_provision_recovers_after_a_late_region_commit(box):
    state = box.set_mesh(0, 0, False, read_lag=True)
    pending = box.home / ".local/state/sigint101/meshtastic-defaults-tx-off-pending"
    pending.mkdir(parents=True)
    state.with_suffix(".pending").write_text("1 9 True 8 True\n", encoding="utf-8")

    first = box.run()
    assert first.returncode == 0, first.stdout + first.stderr
    assert pending.is_dir()
    assert state.read_text() == "1 9 True 8 True\n"
    assert "--set lora." not in box.calls()

    second = box.run()
    assert second.returncode == 0, second.stdout + second.stderr
    assert state.read_text() == "1 9 True 8 False\n"
    assert not pending.exists()
    assert [line.split(" --set ")[1] for line in box.calls().splitlines()
            if " --set lora." in line] == ["lora.tx_enabled false"]


def _short_restore_script(box):
    script = box.home / "provision.sh"
    script.write_text(PROVISION.read_text(encoding="utf-8").replace(
        "readonly MESH_TX_RESTORE_S=30", "readonly MESH_TX_RESTORE_S=3"), encoding="utf-8")
    return script


def test_failed_first_region_write_reports_unset_and_transmit_off(box):
    state = box.set_mesh(0, 0, False, writable=False, profile_status=1)
    pending = box.home / ".local/state/sigint101/meshtastic-defaults-tx-off-pending"
    result = box.run("--configure-lora", script=_short_restore_script(box))
    assert result.returncode != 0
    assert "region is still UNSET" in result.stderr
    assert "transmit is off" in result.stderr
    assert "--configure-lora" in result.stderr
    assert "Transmit may be on now" not in result.stderr
    assert state.read_text() == "0 0 False 8 False\n"
    assert pending.is_dir()
    assert "--set lora.tx_enabled" not in box.calls()


def test_routine_provision_attempts_transmit_recovery_only_once_per_run(box):
    box.set_mesh(1, 9, tx_enabled=True, tx_writable=False)
    pending = box.home / ".local/state/sigint101/meshtastic-defaults-tx-off-pending"
    pending.mkdir(parents=True)
    result = box.run(script=_short_restore_script(box))
    assert result.returncode != 0
    assert "TX restoration pending" in result.stderr
    assert pending.is_dir()
    assert box.calls().count("--set lora.tx_enabled false") == 1


@pytest.mark.parametrize("args", [(), ("--check",)], ids=["apply", "check"])
def test_routine_provision_warns_about_unset_region(box, args):
    box.set_mesh(0, 0, False)
    result = box.run(*args)
    assert result.returncode == 0, result.stdout + result.stderr
    assert re.search(r"^  WARN   .*LoRa region is UNSET.*--configure-lora",
                     result.stdout, re.MULTILINE)
    assert "--set lora." not in box.calls()


@pytest.mark.parametrize("name", ["SIGINT101_MESHTASTIC_TX_POWER_DBM",
                                  "SIGINT101_MESHTASTIC_TX_POWER_MAX_DBM"])
@pytest.mark.parametrize("args", [(), ("--check",)], ids=["apply", "check"])
def test_provision_warns_when_a_power_variable_has_no_opt_in(box, args, name):
    state = box.set_mesh(1, 9, tx_power=14)
    box.env[name] = ""
    result = box.run(*args)
    assert result.returncode == 0, result.stdout + result.stderr
    assert re.search(rf"^  WARN   .*{name}.*--configure-lora", result.stdout, re.MULTILINE)
    assert state.read_text() == "1 9 True 14 False\n"
    assert "--set lora." not in box.calls()


@pytest.mark.parametrize("marked", [False, True], ids=["unmarked", "marked"])
@pytest.mark.parametrize("power,tx_enabled,description", [
    pytest.param(14, True, "14 dBm", id="above-default"),
    pytest.param(0, False, "radio default (0)", id="automatic"),
])
def test_routine_provision_preserves_an_existing_bench_profile(
        box, marked, power, tx_enabled, description):
    marker = box.home / ".local/state/sigint101/meshtastic-defaults"
    if marked:
        marker.mkdir(parents=True)
    state = box.set_mesh(2, 3, False, tx_power=power, tx_enabled=tx_enabled)
    before = state.read_text()

    checked = box.run("--check")
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert "--set lora." not in box.calls()
    applied = box.run()
    assert applied.returncode == 0, applied.stdout + applied.stderr
    assert "--set lora." not in box.calls()
    assert state.read_text() == before
    assert marker.is_dir() == marked
    for result in (checked, applied):
        assert "ok     meshtasticd LoRa region 2, modem preset MEDIUM_SLOW" in result.stdout
        assert f"configured tx_power {description}" in result.stdout
        assert f"tx_enabled {tx_enabled}" in result.stdout
        assert not re.search(r"^  would  .*LoRa", result.stdout, re.MULTILINE)


def _git_update(box, pull, *, branch="main", origin=None):
    course = box.home / "sigint-101"
    advanced = course / "advanced"
    for tool in ("bash", "cp"):
        if not (box.bin / tool).exists():
            found = shutil.which(tool)
            assert found, f"host lacks {tool}, needed to stage a course update"
            (box.bin / tool).symlink_to(found)
    git = box.bin / "git"
    origin_case = f'  *"remote get-url"*) echo "{origin}" ;;\n' if origin else ""
    git.write_text(git.read_text(encoding="utf-8").replace(
        'case "$*" in\n',
        'case "$*" in\n'
        + origin_case
        + f'  *"rev-parse --abbrev-ref"*) echo "{branch}" ;;\n'
        f'  *"rev-parse HEAD"*) if [ -f "{advanced}" ]; then echo fedcba0987654321; '
        'else echo 1234567890abcdef; fi ;;\n'
        f'  *"ls-remote"*) printf "fedcba0987654321\\trefs/heads/{branch}\\n" ;;\n'
        f'  *"pull --ff-only"*) {pull}\n'
        f'    if [ "$?" -ne 0 ]; then exit 1; fi; : > "{advanced}" ;;\n',
        1,
    ), encoding="utf-8")


def test_provision_reexecs_updated_checkout_once_under_the_same_lock(box):
    course = box.home / "sigint-101"
    deployed = course / "deploy" / "provision.sh"
    updated = box.home / "updated-provision.sh"
    source = PROVISION.read_text(encoding="utf-8")
    deployed.write_text(source.replace(
        "step_venv() {", 'step_venv() {\n  [ "$CHECK" = 1 ] || die "stale recipe"',
    ), encoding="utf-8")
    lock = box.home / ".cache/sigint101/install.lock"
    updated.write_text(source.replace(
        "step_venv() {",
        f'step_venv() {{\n  if flock -n "{lock}" "$BASH" -c :; then die "lock lost"; fi\n'
        f'  echo "updated recipe" >> "{box.log}"',
    ), encoding="utf-8")
    _git_update(box, f'cp --remove-destination "{updated}" "{deployed}"', branch="bench")
    state = box.set_mesh(1, 9, tx_power=8)
    box.env["SIGINT101_MESHTASTIC_TX_POWER_DBM"] = "6"

    preview = box.run("--check", "--branch", "bench", "--configure-lora", script=deployed)
    assert preview.returncode == 0, preview.stdout + preview.stderr
    assert "fast-forward only" in preview.stdout
    assert "pull --ff-only" not in box.calls()
    assert "--set lora." not in box.calls()
    assert not lock.exists()
    result = box.run("--branch", "bench", "--configure-lora", script=deployed, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr
    calls = box.calls()
    assert calls.count("pull --ff-only origin bench") == 1
    assert calls.count("updated recipe") == 1
    assert calls.index("pull --ff-only origin bench") < calls.index("updated recipe")
    assert state.read_text() == "1 9 True 6 False\n"


def test_course_update_does_not_pull_from_an_unexpected_origin(box):
    _git_update(box, "exit 18", origin="https://example.invalid/sigint-101")
    result = box.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert "origin is https://example.invalid/sigint-101" in result.stdout
    assert "pull --ff-only" not in box.calls()


def _quickstart_commands(heading):
    quickstart = (REPO / "docs" / "quickstart.md").read_text(encoding="utf-8")
    return quickstart.split(f"\n### {heading}\n", 1)[1].split("```", 2)[1].strip()


def _run_documented_update(box, *, legacy=False):
    commands = [_quickstart_commands("Preview the update"),
                _quickstart_commands("Apply the update")]
    if legacy:
        commands.insert(0, _quickstart_commands("One-time update for older checkouts"))
    # The operator only advances after the current step succeeds.
    return subprocess.run([BASH, "-c", " && ".join(commands)], env=box.env,
                          capture_output=True, text=True, timeout=30)


@pytest.mark.parametrize("pull_fails", [False, True], ids=["updated", "pull-refused"])
def test_documented_update_preserves_bench_profile_from_old_checkout(box, pull_fails):
    deployed = box.home / "sigint-101" / "deploy" / "provision.sh"
    shutil.copyfile(PRE_OPT_IN_PROVISION, deployed)
    deployed.chmod(0o755)
    _git_update(box, "exit 18" if pull_fails else
                f'cp --remove-destination "{PROVISION}" "{deployed}"; chmod +x "{deployed}"')
    if pull_fails:
        _stub(box.bin / "dpkg-query", "exit 1")
    (box.home / ".local/state/sigint101/meshtastic-defaults").mkdir(parents=True)
    state = box.set_mesh(1, 3, False, tx_power=14, tx_enabled=True)
    before = state.read_text()

    result = _run_documented_update(box, legacy=True)
    calls = box.calls()
    assert calls.count("pull --ff-only") == 1
    assert state.read_text() == before
    assert "--set lora." not in calls
    if pull_fails:
        assert result.returncode != 0
        assert all(cmd not in calls for cmd in ("meshtastic ", "apt-get", "sudo reboot"))
        return
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls.index("pull --ff-only") < calls.index("meshtastic ")
    assert "check:" in result.stdout and "provision:" in result.stdout


def test_provision_aborts_apply_before_apt_or_radio_after_failed_pull(box):
    deployed = box.home / "sigint-101" / "deploy" / "provision.sh"
    shutil.copyfile(PROVISION, deployed)
    deployed.chmod(0o755)
    _git_update(box, "exit 18")
    _stub(box.bin / "dpkg-query", "exit 1")
    state = box.set_mesh(1, 3, False, tx_power=14, tx_enabled=True)
    result = subprocess.run([BASH, "-c", f'"{deployed}" && sudo reboot'],
                            env=box.env, capture_output=True, text=True, timeout=10)
    assert result.returncode != 0
    calls = box.calls()
    assert "pull --ff-only" in calls
    assert all(cmd not in calls for cmd in ("meshtastic ", "apt-get", "sudo reboot"))
    assert "fast-forward" in result.stderr
    assert state.read_text() == "1 3 False 14 True\n"


@pytest.mark.parametrize("args", [(), ("--check",)], ids=["apply", "check"])
def test_stopped_meshtasticd_warns_and_keeps_pending_tx_restore(box, args):
    state = box.set_mesh(1, 9, tx_enabled=True, active=False)
    pending = box.home / ".local/state/sigint101/meshtastic-defaults-tx-off-pending"
    pending.mkdir(parents=True)
    result = box.run(*args)
    assert result.returncode == 0, result.stdout + result.stderr
    assert re.search(r"^  WARN   .*TX restoration pending", result.stdout, re.MULTILINE)
    assert "Transmit may be on when meshtasticd starts" in result.stdout
    assert "Hand-over hygiene" in result.stdout
    assert pending.is_dir() and state.read_text() == "1 9 True 8 True\n"
    assert "--set lora." not in box.calls()


def test_provision_check_reports_current_mesh_preset_without_writing(box):
    state = box.set_mesh(1, 0)
    result = box.run("--check", "--configure-lora")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "region US, modem preset LONG_FAST" in result.stdout
    assert re.search(r"^  would  .*LONG_TURBO", result.stdout, re.MULTILINE)
    assert state.read_text() == "1 0 True 8 False\n"
    assert "--set lora." not in box.calls()
    applied = box.run("--configure-lora")
    assert applied.returncode == 0, applied.stdout + applied.stderr
    assert state.read_text() == "1 9 True 8 False\n"


@pytest.mark.parametrize("power,description", [(30, "30 dBm"), (0, "radio default (0)")])
def test_provision_check_reports_mesh_power_drift_without_writing(box, power, description):
    state = box.set_mesh(1, 9, tx_power=power)
    result = box.run("--check", "--configure-lora")
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"configured tx_power {description}" in result.stdout
    assert re.search(r"^  would  .*tx_power (?:to )?8 dBm", result.stdout, re.MULTILINE)
    assert state.read_text() == f"1 9 True {power} False\n"
    assert "--set lora." not in box.calls()


def test_provision_corrects_power_without_overwriting_the_learner_preset(box):
    state = box.set_mesh(1, 0)
    first = box.run("--configure-lora")
    assert first.returncode == 0, first.stdout + first.stderr
    assert state.read_text() == "1 9 True 8 False\n"
    state.write_text("1 0 True 30 False\n", encoding="utf-8")
    checked = box.run("--check", "--configure-lora")
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert re.search(r"^  would  .*tx_power to 8 dBm", checked.stdout, re.MULTILINE)
    assert state.read_text() == "1 0 True 30 False\n"
    second = box.run("--configure-lora")
    assert second.returncode == 0, second.stdout + second.stderr
    assert state.read_text() == "1 0 True 8 False\n"
    assert "region US, modem preset LONG_FAST" in second.stdout
    assert box.calls().count("--set lora.region") == 1
    assert any(line.endswith("--set lora.tx_power 8") and "--set lora.region" not in line
               for line in box.calls().splitlines())
    assert "--set lora.tx_enabled" not in box.calls()


@pytest.mark.parametrize("marked", [False, True])
@pytest.mark.parametrize("power,ceiling", [(2, None), (8, "22"), (8, None)])
def test_provision_leaves_power_at_or_below_the_ceiling(box, marked, power, ceiling):
    if marked:
        (box.home / ".local/state/sigint101/meshtastic-defaults").mkdir(parents=True)
    state = box.set_mesh(1, 0, tx_power=power)
    if ceiling:
        box.env["SIGINT101_MESHTASTIC_TX_POWER_MAX_DBM"] = ceiling

    checked = box.run("--check", "--configure-lora")
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert not re.search(r"^  would  .*tx_power", checked.stdout, re.MULTILINE)
    applied = box.run("--configure-lora")
    assert applied.returncode == 0, applied.stdout + applied.stderr
    assert state.read_text() == f"1 {0 if marked else 9} True {power} False\n"
    assert "--set lora.tx_power" not in box.calls()


@pytest.mark.parametrize("ceiling,requested", [(None, "9"), ("10", "11")],
                         ids=["built-in-ceiling", "module-ceiling"])
def test_provision_refuses_requested_mesh_power_above_the_ceiling(box, ceiling, requested):
    state = box.set_mesh(1, 9)
    box.env["SIGINT101_MESHTASTIC_TX_POWER_DBM"] = requested
    if ceiling is not None:
        box.env["SIGINT101_MESHTASTIC_TX_POWER_MAX_DBM"] = ceiling
    result = box.run("--configure-lora")
    assert result.returncode != 0
    assert f"{requested} dBm" in result.stderr and f"{ceiling or '8'} dBm ceiling" in result.stderr
    assert state.read_text() == "1 9 True 8 False\n"
    assert not box.calls()


@pytest.mark.parametrize("current,ceiling,requested,wanted", [
    (30, "14", "12", 12), (30, "6", None, 6), (2, "14", "12", 12),
    (2, "22", "22", 22), (2, "-9", "-9", -9),
])
def test_provision_uses_an_explicit_module_ceiling(box, current, ceiling, requested, wanted):
    state = box.set_mesh(1, 9, tx_power=current)
    box.env["SIGINT101_MESHTASTIC_TX_POWER_MAX_DBM"] = ceiling
    if requested is not None:
        box.env["SIGINT101_MESHTASTIC_TX_POWER_DBM"] = requested
    result = box.run("--configure-lora")
    assert result.returncode == 0, result.stdout + result.stderr
    assert state.read_text() == f"1 9 True {wanted} False\n"
    assert "--set lora.tx_enabled" not in box.calls()


@pytest.mark.parametrize("variable,value", [
    ("SIGINT101_MESHTASTIC_TX_POWER_DBM", "0"),
    ("SIGINT101_MESHTASTIC_TX_POWER_DBM", "1+8"),
    ("SIGINT101_MESHTASTIC_TX_POWER_DBM", "-226"),
    ("SIGINT101_MESHTASTIC_TX_POWER_DBM", "-10"),
    ("SIGINT101_MESHTASTIC_TX_POWER_DBM", "23"),
    ("SIGINT101_MESHTASTIC_TX_POWER_DBM", "08"),
    ("SIGINT101_MESHTASTIC_TX_POWER_DBM", " 8"),
    ("SIGINT101_MESHTASTIC_TX_POWER_DBM", "abc"),
    ("SIGINT101_MESHTASTIC_TX_POWER_DBM", "a[$(id)]"),
    ("SIGINT101_MESHTASTIC_TX_POWER_MAX_DBM", ""),
    ("SIGINT101_MESHTASTIC_TX_POWER_MAX_DBM", "-10"),
    ("SIGINT101_MESHTASTIC_TX_POWER_MAX_DBM", "23"),
    ("SIGINT101_MESHTASTIC_TX_POWER_MAX_DBM", "256"),
    ("SIGINT101_MESHTASTIC_TX_POWER_MAX_DBM", "9223372036854775808"),
])
def test_provision_refuses_invalid_mesh_power_inputs(box, variable, value):
    box.set_mesh(1, 9)
    box.env[variable] = value
    result = box.run("--check", "--configure-lora")
    assert result.returncode != 0
    assert f"provision: {variable} must be a nonzero whole number" in result.stderr
    assert not box.calls()


def test_provision_help_uses_documented_conducted_power_without_grant_language(box):
    result = box.run("--help")
    assert result.returncode == 0, result.stdout + result.stderr
    assert not box.calls()
    assert "0.0076 W conducted" in result.stdout
    assert "500 kHz Long Turbo" in result.stdout
    help_text = " ".join(result.stdout.split())
    neutral = "SIGINT101_MESHTASTIC_TX_POWER_MAX_DBM use the module's documented conducted power"
    retained = [phrase for phrase in ("FCC ID 2ALPH-E22900M22S", "its own FCC grant")
                if phrase.casefold() in help_text.casefold()]
    assert (neutral in help_text, retained) == (True, []), (
        f"expected {neutral!r} without grant language, found grant references: {retained}"
    )


def test_provision_leaves_inactive_meshtasticd_alone(box):
    box.set_mesh(1, 0, active=False)
    result = box.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert "meshtasticd is not running" in result.stdout
    assert not any(line.startswith("meshtastic ") for line in box.calls().splitlines())
    assert not any("meshtasticd" in line and re.search(r"\b(start|restart|enable)\b", line)
                   for line in box.calls().splitlines())


def test_provision_retries_an_unconfirmed_mesh_default(box):
    state = box.set_mesh(1, 0, writable=False)
    first = box.run("--configure-lora")
    assert first.returncode == 0, first.stdout + first.stderr
    assert "could not confirm US / LONG_TURBO" in first.stdout
    assert state.read_text() == "1 0 True 8 False\n"
    box.set_mesh(1, 0)
    second = box.run("--configure-lora")
    assert second.returncode == 0, second.stdout + second.stderr
    assert state.read_text() == "1 9 True 8 False\n"
    assert box.calls().count("--set lora.region") == 2


def test_provision_does_not_mark_an_unconfirmed_mesh_power_default_done(box):
    state = box.set_mesh(1, 9, tx_power=30, writable=False)
    first = box.run("--configure-lora")
    assert first.returncode == 0, first.stdout + first.stderr
    assert "could not confirm US / LONG_TURBO with tx_power 8 dBm" in first.stdout
    assert state.read_text() == "1 9 True 30 False\n"
    assert not (box.home / ".local/state/sigint101/meshtastic-defaults").exists()

    box.set_mesh(1, 9, tx_power=30)
    second = box.run("--configure-lora")
    assert second.returncode == 0, second.stdout + second.stderr
    assert state.read_text() == "1 9 True 8 False\n"
    assert box.calls().count("--set lora.tx_power 8") == 2


# --- step_power (safe-shutdown watcher provisioning, slice 2a) ------------------


POWER_SOURCE_FILES = (
    "sigint101/__init__.py",
    "sigint101/battery.py",
    "sigint101/power.py",
    "sigint101/power_desktop.py",
    "deploy/system/sigint101-power.service",
    "deploy/system/sigint101-power",
    "deploy/system/sigint101-power-notice.service",
    "deploy/system/sigint101-power-notice",
    "deploy/system/50-sigint101-power.rules",
    "deploy/system/sigint101-power.sysusers.conf",
)


def _setup_power_box(
    box: ProvisionBox,
    tmp_path: Path,
    *,
    i2c_group: str | None = "i2c",
    i2c_gid: int = 998,
    has_i2c_group: bool = True,
    unit_state: str = "enabled",
    notice_unit_state: str = "enabled",
    user_exists: bool = False,
    fail_systemctl_actions: tuple[str, ...] = (),
    interrupt_power_conf_install: Path | None = None,
):
    """Populate a sysroot-backed ProvisionBox with the real power watcher source files."""
    sysroot = tmp_path / "sysroot"
    sysroot.mkdir(exist_ok=True)
    course = box.home / "sigint-101"
    for rel in POWER_SOURCE_FILES:
        src = REPO / rel
        dst = course / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        if os.access(src, os.X_OK):
            dst.chmod(0o755)

    real_cmp = shutil.which("cmp", path="/usr/bin:/bin")
    file_commands = {
        cmd: shutil.which(cmd, path="/usr/bin:/bin")
        for cmd in ("install", "test", "mv", "ln", "rm", "cp")
    }
    assert real_cmp and all(file_commands.values())
    (box.bin / "cmp").unlink()
    _stub(
        box.bin / "cmp",
        'args=()\n'
        'for a in "$@"; do\n'
        '  case "$a" in\n'
        f'    /usr/local/*|/etc/*|/var/lib/*) args+=("{sysroot}$a") ;;\n'
        '    *) args+=("$a") ;;\n'
        '  esac\n'
        'done\n'
        f'exec "{real_cmp}" "${{args[@]}}"\n',
    )
    user_flag = tmp_path / "power-user-created"
    if user_exists:
        user_flag.touch()
    file_dispatch = "".join(
        f'      {cmd}) exec "{path}" "${{args[@]}}" ;;\n' for cmd, path in file_commands.items()
    )
    interrupt_install = ""
    if interrupt_power_conf_install is not None:
        # Die once, after opening install's redirected destination but before copying any bytes.
        interrupt_install = (
            '    if [[ "$cmd" == install ]]; then\n'
            '      dst="${args[-1]}"\n'
            f'      if [[ "$dst" == "{sysroot}/etc/sigint101/"* && '
            f'! -e "{interrupt_power_conf_install}" ]]; then\n'
            '        mkdir -p -- "${dst%/*}" && : > "$dst" || exit 1\n'
            f'        touch "{interrupt_power_conf_install}" || exit 1\n'
            '        kill -KILL "$$"\n'
            '      fi\n'
            '    fi\n'
        )
    _stub(
        box.bin / "sudo",
        f'echo "sudo $*" >> "{box.log}"\n'
        'cmd="$1"; shift\n'
        'case "$cmd" in\n'
        f'  {"|".join(file_commands)})\n'
        '    args=()\n'
        '    for a in "$@"; do\n'
        '      case "$a" in\n'
        f'        /usr/local/*|/etc/*|/var/lib/*) args+=("{sysroot}$a") ;;\n'
        '        *) args+=("$a") ;;\n'
        '      esac\n'
        '    done\n'
        f'{interrupt_install}'
        # Fail the marker install once, before it creates a file in the sysroot.
        '    if [[ "$cmd" == install && -n "${TEST_POWER_MARKER_INSTALL_FAULT:-}" &&\n'
        f'          "${{args[-1]}}" == "{sysroot}/var/lib/sigint101/power.restart-pending" &&\n'
        '          ! -e "$TEST_POWER_MARKER_INSTALL_FAULT" ]]; then\n'
        '      : > "$TEST_POWER_MARKER_INSTALL_FAULT"\n'
        '      exit 1\n'
        '    fi\n'
        # The link can succeed even though the command reports failure. Mark it only once.
        '    if [[ "$cmd" == ln && -n "${TEST_POWER_CONF_LINK_FAULT:-}" &&\n'
        f'          "${{args[-1]}}" == "{sysroot}/etc/sigint101/power.conf" &&\n'
        '          ! -e "$TEST_POWER_CONF_LINK_FAULT" ]]; then\n'
        f'      "{file_commands["ln"]}" "${{args[@]}}" || exit $?\n'
        '      : > "$TEST_POWER_CONF_LINK_FAULT"\n'
        '      exit 1\n'
        '    fi\n'
        '    case "$cmd" in\n'
        f'{file_dispatch}'
        '    esac\n'
        '    ;;\n'
        '  systemd-sysusers|useradd)\n'
        f'    touch "{user_flag}"\n'
        '    exit 0 ;;\n'
        '  systemctl)\n'
        f'    exec "{box.bin}/systemctl" "$@"\n'
        '    ;;\n'
        '  tee) exec cat >/dev/null ;;\n'
        '  *) exit 0 ;;\n'
        'esac\n',
    )
    # An apply can see the previous run's fault clear or a change to the owner's unit state.
    box.env["TEST_POWER_UNIT_STATE"] = unit_state
    box.env["TEST_POWER_SYSTEMCTL_FAILURES"] = "\n".join(fail_systemctl_actions)
    _stub(
        box.bin / "systemctl",
        f'echo "systemctl $*" >> "{box.log}"\n'
        'case "$*" in\n'
        '  "get-default") echo graphical.target; exit 0 ;;\n'
        '  "is-enabled sigint101-power.service")\n'
        '    echo "$TEST_POWER_UNIT_STATE"\n'
        '    [ "$TEST_POWER_UNIT_STATE" = "enabled" ] ;;\n'
        '  "--user is-enabled sigint101-power-notice.service")\n'
        f'    echo "{notice_unit_state}"\n'
        f'    [ "{notice_unit_state}" = "enabled" ] ;;\n'
        '  *)\n'
        '    if [[ -n "$*" ]] && grep -Fxq -- "$*" <<< "$TEST_POWER_SYSTEMCTL_FAILURES"; then\n'
        '      exit 1\n'
        '    fi\n'
        '    exit 0 ;;\n'
        'esac\n',
    )
    if i2c_group is None:
        _stub(box.bin / "stat", 'echo "stat: cannot stat /dev/i2c-1" >&2; exit 1')
    else:
        _stub(
            box.bin / "stat",
            'if [ "$*" = "-c %G /dev/i2c-1" ]; then\n'
            f'  echo "{i2c_group}"; exit 0\n'
            'fi\n'
            'exit 1',
        )
    i2c_group_line = (
        'if [ "$1" = "group" ] && [ "$2" = "i2c" ]; then echo "i2c:x:998:"; exit 0; fi\n'
        if has_i2c_group
        else ""
    )
    _stub(
        box.bin / "getent",
        'if [ "$1" = "passwd" ] && [ "$2" = "sigint101-power" ]; then\n'
        f'  if [ -f "{user_flag}" ]; then\n'
        '    echo "sigint101-power:x:997:997::/nonexistent:/usr/sbin/nologin"\n'
        '    exit 0\n'
        '  fi\n'
        '  exit 2\n'
        'fi\n'
        f'{i2c_group_line}'
        f'if [ "$1" = "group" ] && [ "$2" = "{i2c_group or ""}" ]; then\n'
        f'  echo "{i2c_group}:x:{i2c_gid}:"; exit 0\n'
        'fi\n'
        'exit 2',
    )
    for extra in ("install", "mktemp", "touch"):
        found = shutil.which(extra)
        assert found
        if not (box.bin / extra).exists():
            (box.bin / extra).symlink_to(found)
    return sysroot


def _power_section(stdout: str) -> str:
    found = re.search(
        r"^==> Low-battery power watcher[^\n]*\n(.*?)(?=^==> |\Z)",
        stdout,
        re.MULTILINE | re.DOTALL,
    )
    assert found, f"no power watcher section in output:\n{stdout}"
    return found.group(1)


def test_step_power_installs_files_is_idempotent_and_preserves_power_conf(box, tmp_path):
    sysroot = _setup_power_box(box, tmp_path)

    # --check writes nothing.
    chk = box.run("--check")
    assert chk.returncode == 0, chk.stdout + chk.stderr
    assert "  would  " in _power_section(chk.stdout)
    assert not (sysroot / "usr/local/lib/systemd/system/sigint101-power.service").exists()
    assert not (sysroot / "etc/systemd/system/sigint101-power.service").exists()
    assert not (sysroot / "etc/sigint101/power.conf").exists()

    # First apply installs the watcher files (unit under /usr/local/lib/systemd/system so /etc
    # stays free for systemctl mask), creates the user, enables the unit, and ships power.conf.
    first = box.run()
    assert first.returncode == 0, first.stdout + first.stderr
    expected_installed = [
        "usr/local/lib/systemd/system/sigint101-power.service",
        "usr/local/bin/sigint101-power",
        "usr/local/bin/sigint101-power-notice",
        "usr/local/lib/sigint101-power/sigint101/__init__.py",
        "usr/local/lib/sigint101-power/sigint101/battery.py",
        "usr/local/lib/sigint101-power/sigint101/power.py",
        "usr/local/lib/sigint101-power/sigint101/power_desktop.py",
        "etc/polkit-1/rules.d/50-sigint101-power.rules",
        "usr/local/lib/sysusers.d/sigint101-power.conf",
    ]
    for rel in expected_installed:
        assert (sysroot / rel).is_file(), f"missing installed {rel}"
    assert (box.home / ".config/systemd/user/sigint101-power-notice.service").is_file()
    assert not (sysroot / "etc/systemd/system/sigint101-power.service").exists()
    # Move the first-apply pin from a missing config to a shipped, armed config.
    conf = sysroot / "etc/sigint101/power.conf"
    assert conf.is_file(), "first apply did not create /etc/sigint101/power.conf"
    assert stat.S_IMODE(conf.stat().st_mode) == 0o644
    assert load_power_config(conf) == (pytest.approx(9.9), "", 0.0, [])
    sec1 = _power_section(first.stdout)
    assert re.search(r"^  did    .*/etc/sigint101/power\.conf\b", sec1, re.MULTILINE), sec1
    assert "enable --now sigint101-power.service" in box.calls()
    assert "--user enable --now sigint101-power-notice.service" in box.calls()

    # Plant an operator power.conf and confirm a second run makes 0 changes and preserves it.
    conf = sysroot / "etc/sigint101/power.conf"
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text("SIGINT101_POWER_THRESHOLD_V=9.50\n", encoding="utf-8")
    second = box.run()
    assert second.returncode == 0, second.stdout + second.stderr
    sec2 = _power_section(second.stdout)
    assert "  did    " not in sec2 and "  would  " not in sec2
    assert conf.read_text(encoding="utf-8") == "SIGINT101_POWER_THRESHOLD_V=9.50\n"


def test_step_power_check_previews_missing_power_conf_without_writing(box, tmp_path):
    sysroot = _setup_power_box(box, tmp_path)

    check = box.run("--check")
    assert check.returncode == 0, check.stdout + check.stderr
    assert not list(sysroot.iterdir())
    sec = _power_section(check.stdout)
    assert re.search(r"^  would  .*/etc/sigint101/power\.conf\b", sec, re.MULTILINE), sec


def test_step_power_interrupted_first_install_does_not_publish_partial_power_conf(box, tmp_path):
    interrupted = tmp_path / "power-conf-install-interrupted"
    sysroot = _setup_power_box(box, tmp_path, interrupt_power_conf_install=interrupted)
    box.env["TMPDIR"] = str(tmp_path)
    conf = sysroot / "etc/sigint101/power.conf"
    armed = (9.9, "", 0.0, [])

    first = box.run()
    assert interrupted.is_file(), first.stdout + first.stderr
    assert first.returncode != 0, first.stdout + first.stderr
    assert not conf.exists() or load_power_config(conf) == armed, (
        "interrupted install left an incomplete /etc/sigint101/power.conf"
    )

    second = box.run()
    assert second.returncode == 0, second.stdout + second.stderr
    assert load_power_config(conf) == armed
    assert stat.S_IMODE(conf.stat().st_mode) == 0o644


def test_step_power_creates_missing_power_conf_and_restarts_installed_watcher_once(box, tmp_path):
    sysroot = _setup_power_box(box, tmp_path)
    conf = sysroot / "etc/sigint101/power.conf"
    # Install the current watcher before removing only its config, so no stale unit can restart it.
    first = box.run()
    assert first.returncode == 0, first.stdout + first.stderr
    assert "systemctl enable --now sigint101-power.service" in box.calls().splitlines()
    conf.unlink(missing_ok=True)
    restart = "systemctl restart sigint101-power.service"
    restarts_before = box.calls().splitlines().count(restart)

    second = box.run()
    assert second.returncode == 0, second.stdout + second.stderr
    assert conf.is_file(), "apply did not create power.conf for the installed watcher"
    sec2 = _power_section(second.stdout)
    assert re.search(r"^  did    .*/etc/sigint101/power\.conf\b", sec2, re.MULTILINE), sec2
    assert box.calls().splitlines().count(restart) == restarts_before + 1
    contents = conf.read_bytes()

    third = box.run()
    assert third.returncode == 0, third.stdout + third.stderr
    sec3 = _power_section(third.stdout)
    assert conf.read_bytes() == contents
    assert "  did    " not in sec3 and "  would  " not in sec3
    assert box.calls().splitlines().count(restart) == restarts_before + 1


POWER_ENABLE = "enable --now sigint101-power.service"
POWER_RESTART = "restart sigint101-power.service"


def _power_start_calls(box):
    actions = (POWER_ENABLE, "start sigint101-power.service", POWER_RESTART)
    start_calls = {f"systemctl {action}" for action in actions}
    return [line for line in box.calls().splitlines() if line in start_calls]


def _install_watcher_and_remove_power_conf(box, sysroot):
    first = box.run()
    assert first.returncode == 0, first.stdout + first.stderr
    assert _power_start_calls(box) == [f"systemctl {POWER_ENABLE}"]
    # Leave the installed unit and its other files unchanged.
    conf = sysroot / "etc/sigint101/power.conf"
    conf.unlink()
    box.log.write_text("", encoding="utf-8")
    return conf


def _fail_power_config_restart(box, tmp_path):
    sysroot = _setup_power_box(box, tmp_path)
    conf = _install_watcher_and_remove_power_conf(box, sysroot)
    box.env["TEST_POWER_SYSTEMCTL_FAILURES"] = POWER_RESTART
    failed = box.run()
    assert failed.returncode == 0, failed.stdout + failed.stderr
    sec = _power_section(failed.stdout)
    assert "  WARN   " in sec and "did not start" in sec, sec
    assert _power_start_calls(box) == [f"systemctl {POWER_RESTART}"]
    assert load_power_config(conf) == (9.9, "", 0.0, [])
    box.env["TEST_POWER_SYSTEMCTL_FAILURES"] = ""
    box.log.write_text("", encoding="utf-8")


def test_step_power_retries_failed_config_only_restart_once(box, tmp_path):
    _fail_power_config_restart(box, tmp_path)

    retry = box.run()
    assert retry.returncode == 0, retry.stdout + retry.stderr
    sec = _power_section(retry.stdout)
    assert _power_start_calls(box) == [f"systemctl {POWER_RESTART}"], (
        f"next apply must retry the failed restart exactly once:\n{sec}"
    )
    assert any(
        line.startswith("  did    ") and "restart" in line and "sigint101-power.service" in line
        for line in sec.splitlines()
    ), sec

    box.log.write_text("", encoding="utf-8")
    repeat = box.run()
    assert repeat.returncode == 0, repeat.stdout + repeat.stderr
    assert not _power_start_calls(box)
    sec = _power_section(repeat.stdout)
    assert "  did    " not in sec and "  would  " not in sec, sec


def test_step_power_retries_failed_first_start_once(box, tmp_path):
    sysroot = _setup_power_box(
        box, tmp_path, unit_state="disabled", fail_systemctl_actions=(POWER_ENABLE,)
    )
    first = box.run()
    assert first.returncode == 0, first.stdout + first.stderr
    sec = _power_section(first.stdout)
    assert "  WARN   " in sec and "did not start" in sec, sec
    assert _power_start_calls(box) == [f"systemctl {POWER_ENABLE}"]
    assert (sysroot / "usr/local/lib/systemd/system/sigint101-power.service").is_file()

    # enable --now created the enablement links before the start request failed.
    box.env["TEST_POWER_UNIT_STATE"] = "enabled"
    box.env["TEST_POWER_SYSTEMCTL_FAILURES"] = ""
    box.log.write_text("", encoding="utf-8")
    retry = box.run()
    assert retry.returncode == 0, retry.stdout + retry.stderr
    assert len(_power_start_calls(box)) == 1, (
        f"next apply must retry the first start exactly once:\n{_power_section(retry.stdout)}"
    )

    box.log.write_text("", encoding="utf-8")
    repeat = box.run()
    assert repeat.returncode == 0, repeat.stdout + repeat.stderr
    assert not _power_start_calls(box)


def test_step_power_retries_first_apply_after_pending_marker_install_fails(box, tmp_path):
    sysroot = _setup_power_box(box, tmp_path, unit_state="disabled")
    conf = sysroot / "etc/sigint101/power.conf"
    contents = b"SIGINT101_POWER_THRESHOLD_V=9.50\n"
    conf.parent.mkdir(parents=True)
    conf.write_bytes(contents)
    interrupted = tmp_path / "power-marker-install-failed"
    box.env["TEST_POWER_MARKER_INSTALL_FAULT"] = str(interrupted)

    first = box.run()
    assert interrupted.is_file(), first.stdout + first.stderr

    # Carry actual enablement forward. Installing a unit file alone does not enable it.
    enable = re.compile(r"^systemctl enable (?:\S+ )*sigint101-power\.service(?: |$)", re.MULTILINE)
    if enable.search(box.calls()):
        box.env["TEST_POWER_UNIT_STATE"] = "enabled"
    starts_before_retry = len(_power_start_calls(box))

    retry = box.run()
    assert retry.returncode == 0, retry.stdout + retry.stderr
    sec = _power_section(retry.stdout)
    assert len(_power_start_calls(box)) == starts_before_retry + 1, (
        f"next apply must start the watcher exactly once after the marker write failed:\n{sec}"
    )
    assert "sigint101-power.service turned off by the owner" not in sec, sec
    assert conf.read_bytes() == contents
    assert enable.search(box.calls()), "the watcher must be enabled after the retry"

    box.env["TEST_POWER_UNIT_STATE"] = "enabled"
    box.log.write_text("", encoding="utf-8")
    repeat = box.run()
    assert repeat.returncode == 0, repeat.stdout + repeat.stderr
    assert not _power_start_calls(box)


def test_step_power_restarts_once_after_interrupted_power_conf_publish(box, tmp_path):
    sysroot = _setup_power_box(box, tmp_path)
    conf = _install_watcher_and_remove_power_conf(box, sysroot)
    interrupted = tmp_path / "power-conf-link-interrupted"
    box.env["TEST_POWER_CONF_LINK_FAULT"] = str(interrupted)
    fault = box.run()
    assert interrupted.is_file(), fault.stdout + fault.stderr

    del box.env["TEST_POWER_CONF_LINK_FAULT"]
    retry = box.run()
    assert retry.returncode == 0, retry.stdout + retry.stderr
    assert load_power_config(conf) == (9.9, "", 0.0, [])
    assert stat.S_IMODE(conf.stat().st_mode) == 0o644
    assert _power_start_calls(box) == [f"systemctl {POWER_RESTART}"], (
        "the publish apply or its retry must restart the watcher, exactly once across both"
    )

    box.log.write_text("", encoding="utf-8")
    repeat = box.run()
    assert repeat.returncode == 0, repeat.stdout + repeat.stderr
    assert not _power_start_calls(box)


def test_step_power_pending_retry_respects_owner_disable(box, tmp_path):
    _fail_power_config_restart(box, tmp_path)
    box.env["TEST_POWER_UNIT_STATE"] = "disabled"

    retry = box.run()
    assert retry.returncode == 0, retry.stdout + retry.stderr
    assert not _power_start_calls(box)
    sec = _power_section(retry.stdout)
    assert "  skip   sigint101-power.service turned off by the owner (disabled)" in sec, sec


@pytest.mark.parametrize(
    "contents",
    [b"SIGINT101_POWER_THRESHOLD_V=9.50\n", b"# SIGINT101_POWER_THRESHOLD_V=9.50\n", b""],
    ids=["owner-threshold", "commented-out", "empty"],
)
def test_step_power_preserves_existing_power_conf(box, tmp_path, contents):
    sysroot = _setup_power_box(box, tmp_path)
    conf = sysroot / "etc/sigint101/power.conf"
    conf.parent.mkdir(parents=True)
    conf.write_bytes(contents)

    for args in (("--check",), ()):
        res = box.run(*args)
        assert res.returncode == 0, res.stdout + res.stderr
        assert conf.read_bytes() == contents
        sec = _power_section(res.stdout)
        assert not re.search(r"^  (?:did|would) +.*/etc/sigint101/power\.conf\b", sec, re.MULTILINE)


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read a mode-000 power.conf")
@pytest.mark.parametrize("unit_state", ["enabled", "disabled"])
@pytest.mark.parametrize(
    "contents",
    [b"# SIGINT101_POWER_THRESHOLD_V=9.50\n", b"SIGINT101_POWER_THRESHOLD_V=9.50\n"],
    ids=["commented-out", "owner-threshold"],
)
def test_step_power_preserves_unreadable_power_conf(box, tmp_path, unit_state, contents):
    sysroot = _setup_power_box(box, tmp_path, unit_state=unit_state, user_exists=True)
    # The unit must already exist for disabled to mean an owner's choice, not first install.
    unit = sysroot / "usr/local/lib/systemd/system/sigint101-power.service"
    unit.parent.mkdir(parents=True)
    shutil.copyfile(REPO / "deploy/system/sigint101-power.service", unit)
    conf = sysroot / "etc/sigint101/power.conf"
    conf.parent.mkdir(parents=True)
    conf.write_bytes(contents)
    conf.chmod(0o000)
    assert not os.access(conf, os.R_OK)

    result = box.run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert conf.is_file(), "apply removed unreadable /etc/sigint101/power.conf"
    conf.chmod(0o600)
    assert conf.read_bytes() == contents, "apply replaced unreadable /etc/sigint101/power.conf"
    assert not re.search(r"^  did +.*/etc/sigint101/power\.conf\b", result.stdout, re.MULTILINE)


@pytest.mark.parametrize("marker", ["current.json", "control.json"])
def test_step_power_does_not_write_power_conf_on_managed_box(box, tmp_path, marker):
    sysroot = _setup_power_box(box, tmp_path)
    updater = box.home / ".local/state/sigint101-updater"
    updater.mkdir(parents=True)
    (updater / marker).write_text("{}\n", encoding="utf-8")

    for args in (("--check",), ()):
        res = box.run(*args)
        if marker == "current.json" and not args:
            assert res.returncode == 1, res.stdout + res.stderr
            assert "enrolled" in res.stderr
        else:
            assert res.returncode == 0, res.stdout + res.stderr
            assert "managed box" in _power_section(res.stdout)
        assert not (sysroot / "etc/sigint101/power.conf").exists()


def test_step_power_group_dropin_resets_list_refuses_root_and_warns_when_missing(box, tmp_path):
    # (i) Non-system group i2cdev (GID >= 100) writes reset+add drop-in.
    sysroot = _setup_power_box(box, tmp_path, i2c_group="i2cdev", i2c_gid=120)
    res = box.run()
    assert res.returncode == 0, res.stdout + res.stderr
    dropin = sysroot / "etc/systemd/system/sigint101-power.service.d/10-i2c-group.conf"
    assert dropin.is_file()
    assert dropin.read_text(encoding="utf-8") == (
        "[Service]\nSupplementaryGroups=\nSupplementaryGroups=i2cdev\n"
    )

    # (ii) root (or GID < 100) warns and writes no drop-in.
    for grp, gid in [("root", 0), ("staff", 50)]:
        d2 = tmp_path / f"grp-{grp}"
        d2.mkdir()
        b2 = ProvisionBox(d2)
        s2 = _setup_power_box(b2, d2, i2c_group=grp, i2c_gid=gid)
        r2 = b2.run()
        assert r2.returncode == 0, r2.stdout + r2.stderr
        assert "  WARN   " in _power_section(r2.stdout)
        assert not (s2 / "etc/systemd/system/sigint101-power.service.d/10-i2c-group.conf").exists()

    # (iii) /dev/i2c-1 missing warns and writes no drop-in.
    d3 = tmp_path / "missing-i2c"
    d3.mkdir()
    b3 = ProvisionBox(d3)
    s3 = _setup_power_box(b3, d3, i2c_group=None)
    r3 = b3.run()
    assert r3.returncode == 0, r3.stdout + r3.stderr
    sec3 = _power_section(r3.stdout)
    assert "  WARN   " in sec3 and "I2C not enabled" in sec3
    assert not (s3 / "etc/systemd/system/sigint101-power.service.d/10-i2c-group.conf").exists()


def test_step_power_skips_older_checkout_and_managed_updater_and_respects_owner_state(
    box, tmp_path
):
    # (a) Older/partial checkout (default ProvisionBox has no deploy/system/ or power.py):
    # warns and continues.
    for args in ((), ("--check",)):
        res = box.run(*args)
        assert res.returncode == 0, res.stdout + res.stderr
        assert "  WARN   " in _power_section(res.stdout)
        assert "Hand-over hygiene" in res.stdout

    # (b) Any non-enabled unit state on an already-installed unit skips and never re-enables.
    for state in ("disabled", "masked", "masked-runtime", "static"):
        d_st = tmp_path / f"st-{state}"
        d_st.mkdir()
        b_st = ProvisionBox(d_st)
        s_st = _setup_power_box(b_st, d_st, unit_state=state, user_exists=True)
        # Pre-install unit so it's not first install.
        unit_dst = s_st / "usr/local/lib/systemd/system/sigint101-power.service"
        unit_dst.parent.mkdir(parents=True, exist_ok=True)
        unit_dst.write_text("[Unit]\nDescription=old\n", encoding="utf-8")
        for args in (("--check",), ()):
            r_st = b_st.run(*args)
            assert r_st.returncode == 0, r_st.stdout + r_st.stderr
            sec = _power_section(r_st.stdout)
            assert "turned off by the owner" in sec and state in sec
            assert "enable --now sigint101-power.service" not in b_st.calls()
            assert "restart sigint101-power.service" not in b_st.calls()

    # (c) Managed updater enrollment markers: --check skips step_power with WARN and installs
    # nothing; a mutating run with current.json is refused upfront by the Slice A admission gate.
    for marker in ("current.json", "control.json"):
        d_m = tmp_path / f"mgr-{marker}"
        d_m.mkdir()
        b_m = ProvisionBox(d_m)
        s_m = _setup_power_box(b_m, d_m)
        updater = b_m.home / ".local/state/sigint101-updater"
        updater.mkdir(parents=True, exist_ok=True)
        (updater / marker).write_text("{}\n", encoding="utf-8")
        for args in (("--check",), ()):
            r_m = b_m.run(*args)
            if marker == "current.json" and args == ():
                assert r_m.returncode == 1, r_m.stdout + r_m.stderr
                assert "enrolled" in r_m.stderr
            else:
                assert r_m.returncode == 0, r_m.stdout + r_m.stderr
                sec = _power_section(r_m.stdout)
                assert "  WARN   " in sec and "managed box" in sec
            assert not (s_m / "usr/local/lib/systemd/system/sigint101-power.service").exists()


def test_step_power_warns_and_continues_when_unit_start_or_restart_fails(box, tmp_path):
    # F1: a failed enable --now or restart must warn and let provision.sh finish later steps.
    sysroot = _setup_power_box(
        box,
        tmp_path,
        fail_systemctl_actions=(
            "enable --now sigint101-power.service",
            "restart sigint101-power.service",
        ),
    )
    first = box.run()
    assert first.returncode == 0, first.stdout + first.stderr
    sec1 = _power_section(first.stdout)
    assert "  WARN   " in sec1 and "did not start" in sec1
    assert "Meshtastic LoRa defaults" in first.stdout
    assert "Stock Nomad pieces" in first.stdout
    assert "Hand-over hygiene" in first.stdout

    # Mutate an installed file so the second run tries to restart; must also warn and continue.
    installed_power = sysroot / "usr/local/lib/sigint101-power/sigint101/power.py"
    installed_power.write_text("# stale\n", encoding="utf-8")
    second = box.run()
    assert second.returncode == 0, second.stdout + second.stderr
    sec2 = _power_section(second.stdout)
    assert "  WARN   " in sec2 and "did not start" in sec2
    assert "Hand-over hygiene" in second.stdout


def test_step_power_writes_reset_only_dropin_when_i2c_group_is_absent(box, tmp_path):
    # F1: when a box lacks the i2c group (and /dev/i2c-1 is missing or refused), write a
    # reset-only drop-in so SupplementaryGroups=i2c never fails unit startup with 216/GROUP.
    for case, i2c_group, i2c_gid in [("missing", None, 0), ("root", "root", 0)]:
        d = tmp_path / f"no-i2c-{case}"
        d.mkdir()
        b = ProvisionBox(d)
        s = _setup_power_box(
            b, d, i2c_group=i2c_group, i2c_gid=i2c_gid, has_i2c_group=False
        )
        res = b.run()
        assert res.returncode == 0, res.stdout + res.stderr
        dropin = s / "etc/systemd/system/sigint101-power.service.d/10-i2c-group.conf"
        assert dropin.is_file(), f"missing reset-only drop-in for {case}"
        assert dropin.read_text(encoding="utf-8") == "[Service]\nSupplementaryGroups=\n"


def test_step_power_preserves_masked_unit_symlink_without_overwriting(box, tmp_path):
    # F2: unit installs under /usr/local/lib/systemd/system so an owner mask symlink in
    # /etc/systemd/system works and is never overwritten, and a masked unit is skipped before
    # any file install runs.
    sysroot = _setup_power_box(box, tmp_path, unit_state="masked", user_exists=True)
    mask_target = tmp_path / "dev-null-standin"
    mask_target.write_text("", encoding="utf-8")
    etc_mask = sysroot / "etc/systemd/system/sigint101-power.service"
    etc_mask.parent.mkdir(parents=True, exist_ok=True)
    etc_mask.symlink_to(mask_target)

    # Also plant a pre-existing vendor unit and prove masked skips before overwriting it.
    vendor_unit = sysroot / "usr/local/lib/systemd/system/sigint101-power.service"
    vendor_unit.parent.mkdir(parents=True, exist_ok=True)
    vendor_unit.write_text("# pre-existing\n", encoding="utf-8")

    res = box.run()
    assert res.returncode == 0, res.stdout + res.stderr
    sec = _power_section(res.stdout)
    assert "turned off by the owner" in sec and "masked" in sec
    assert etc_mask.is_symlink() and etc_mask.resolve() == mask_target.resolve()
    assert vendor_unit.read_text(encoding="utf-8") == "# pre-existing\n"
    assert not (sysroot / "usr/local/bin/sigint101-power").exists()


def test_step_power_respects_disabled_or_masked_desktop_notice_user_unit(box, tmp_path):
    for state in ("disabled", "masked"):
        d = tmp_path / f"notice-{state}"
        d.mkdir()
        b = ProvisionBox(d)
        _setup_power_box(b, d, notice_unit_state=state, user_exists=True)
        user_unit = b.home / ".config/systemd/user/sigint101-power-notice.service"
        user_unit.parent.mkdir(parents=True, exist_ok=True)
        user_unit.write_text("# owner copy\n", encoding="utf-8")
        res = b.run()
        assert res.returncode == 0, res.stdout + res.stderr
        sec = _power_section(res.stdout)
        assert "sigint101-power-notice.service turned off by the owner" in sec
        assert state in sec
        assert "--user enable --now sigint101-power-notice.service" not in b.calls()
        assert "--user restart sigint101-power-notice.service" not in b.calls()
        if state == "masked":
            assert user_unit.read_text(encoding="utf-8") == "# owner copy\n"


def test_f5_failed_first_notice_enable_retries_on_next_run_without_blaming_owner(box, tmp_path):
    """F5: a refused first enable of sigint101-power-notice.service records a pending install and
    retries on the next run rather than mistaking it for an owner disable."""
    _setup_power_box(
        box,
        tmp_path,
        notice_unit_state="disabled",
        fail_systemctl_actions=("--user enable --now sigint101-power-notice.service",),
    )
    first = box.run()
    assert first.returncode == 0, first.stdout + first.stderr
    sec1 = _power_section(first.stdout)
    assert "  WARN   " in sec1 and "sigint101-power-notice.service" in sec1
    assert "Hand-over hygiene" in first.stdout

    # Restore enable on the next run (unit is still reported disabled until enable succeeds).
    _setup_power_box(
        box,
        tmp_path,
        notice_unit_state="disabled",
        user_exists=True,
        fail_systemctl_actions=(),
    )
    box.log.write_text("", encoding="utf-8")
    second = box.run()
    assert second.returncode == 0, second.stdout + second.stderr
    sec2 = _power_section(second.stdout)
    assert "--user enable --now sigint101-power-notice.service" in box.calls()
    assert "turned off by the owner" not in sec2
    assert "enable and start sigint101-power-notice.service" in sec2

    # Once the initial enable succeeded, a later disabled state IS attributed to the owner.
    box.log.write_text("", encoding="utf-8")
    third = box.run()
    assert third.returncode == 0, third.stdout + third.stderr
    sec3 = _power_section(third.stdout)
    assert "sigint101-power-notice.service turned off by the owner" in sec3
    assert "--user enable --now sigint101-power-notice.service" not in box.calls()


def test_f6_refused_user_daemon_reload_on_disabled_update_warns_and_continues(box, tmp_path):
    """F6: updating a disabled user unit when `systemctl --user daemon-reload` fails warns and
    lets the rest of provision.sh finish."""
    _setup_power_box(
        box,
        tmp_path,
        notice_unit_state="disabled",
        user_exists=True,
        fail_systemctl_actions=("--user daemon-reload",),
    )
    user_unit = box.home / ".config/systemd/user/sigint101-power-notice.service"
    user_unit.parent.mkdir(parents=True, exist_ok=True)
    user_unit.write_text("# older unit copy\n", encoding="utf-8")

    res = box.run()
    assert res.returncode == 0, res.stdout + res.stderr
    sec = _power_section(res.stdout)
    assert "  WARN   " in sec and "daemon-reload" in sec
    assert "Meshtastic LoRa defaults" in res.stdout
    assert "Stock Nomad pieces" in res.stdout
    assert "Hand-over hygiene" in res.stdout


def test_r4_f5_partially_enabled_notice_keeps_pending_marker_and_retries_start(box, tmp_path):
    """F5: if enable --now created links before starting failed, is-enabled returns enabled while
    the service is stopped; provision must keep the pending marker and retry start until start
    succeeds or active state is confirmed."""
    def _configure_notice_state(
        *, enabled: bool, active: bool, fail_actions: tuple[str, ...] = ()
    ):
        _setup_power_box(
            box,
            tmp_path,
            notice_unit_state="enabled" if enabled else "disabled",
            user_exists=True,
            fail_systemctl_actions=fail_actions,
        )
        # Override systemctl stub to model is-active --quiet independently of is-enabled.
        fail_cases = "\n".join(f'  "{act}") exit 1 ;;' for act in fail_actions)
        is_active_rc = 0 if active else 3
        _stub(
            box.bin / "systemctl",
            f'echo "systemctl $*" >> "{box.log}"\n'
            'case "$*" in\n'
            '  "get-default") echo graphical.target; exit 0 ;;\n'
            '  "is-enabled sigint101-power.service") echo "enabled"; exit 0 ;;\n'
            '  "--user is-enabled sigint101-power-notice.service")\n'
            f'    echo "{"enabled" if enabled else "disabled"}"\n'
            f'    exit {0 if enabled else 1} ;;\n'
            '  "--user is-active --quiet sigint101-power-notice.service")\n'
            f'    exit {is_active_rc} ;;\n'
            f'{fail_cases}\n'
            '  *) exit 0 ;;\n'
            'esac\n',
        )

    pending = box.home / ".config/systemd/user/.sigint101-power-notice.enable-pending"

    # Run 1: initial enable --now fails (links created, start failed) -> leaves pending marker.
    _configure_notice_state(
        enabled=False,
        active=False,
        fail_actions=("--user enable --now sigint101-power-notice.service",),
    )
    r1 = box.run()
    assert r1.returncode == 0, r1.stdout + r1.stderr
    assert pending.is_file()

    # Run 2: is-enabled is now 'enabled', service still stopped, and start fails too -> marker
    # stays in place, warns, and does NOT claim "enabled and up to date".
    box.log.write_text("", encoding="utf-8")
    _configure_notice_state(
        enabled=True,
        active=False,
        fail_actions=("--user start sigint101-power-notice.service",),
    )
    r2 = box.run()
    assert r2.returncode == 0, r2.stdout + r2.stderr
    sec2 = _power_section(r2.stdout)
    assert "--user start sigint101-power-notice.service" in box.calls(), box.calls()
    assert pending.is_file(), "pending marker was removed even though start failed"
    assert "sigint101-power-notice.service enabled and up to date" not in sec2, sec2
    assert "  WARN   " in sec2, sec2

    # Run 3: start succeeds -> clears pending marker and reports start.
    box.log.write_text("", encoding="utf-8")
    _configure_notice_state(enabled=True, active=False, fail_actions=())
    r3 = box.run()
    assert r3.returncode == 0, r3.stdout + r3.stderr
    sec3 = _power_section(r3.stdout)
    assert "--user start sigint101-power-notice.service" in box.calls(), box.calls()
    assert not pending.exists(), "pending marker should clear once start succeeds"
    assert "start sigint101-power-notice.service" in sec3, sec3

    # Run 4: after completed install, owner disables unit -> respected (never re-enabled/started).
    box.log.write_text("", encoding="utf-8")
    _configure_notice_state(enabled=False, active=False, fail_actions=())
    r4 = box.run()
    assert r4.returncode == 0, r4.stdout + r4.stderr
    sec4 = _power_section(r4.stdout)
    assert "turned off by the owner" in sec4, sec4
    assert "--user start sigint101-power-notice.service" not in box.calls()
    assert "--user enable --now sigint101-power-notice.service" not in box.calls()


def test_r4_f6_refused_user_reload_warns_on_both_enabled_and_disabled_updates(box, tmp_path):
    """F6: refused --user daemon-reload warns on BOTH enabled and disabled unit updates, reports
    reload and restart outcomes separately, and lets the rest of provision.sh succeed."""
    for state in ("enabled", "disabled"):
        d = tmp_path / f"f6-{state}"
        d.mkdir()
        b = ProvisionBox(d)
        _setup_power_box(
            b,
            d,
            notice_unit_state=state,
            user_exists=True,
            fail_systemctl_actions=("--user daemon-reload",),
        )
        user_unit = b.home / ".config/systemd/user/sigint101-power-notice.service"
        user_unit.parent.mkdir(parents=True, exist_ok=True)
        user_unit.write_text("# older unit copy\n", encoding="utf-8")

        res = b.run()
        assert res.returncode == 0, res.stdout + res.stderr
        sec = _power_section(res.stdout)
        assert "  WARN   " in sec and "daemon-reload" in sec, (state, sec)
        assert "reload and restart" not in sec, (
            f"{state}: must report reload and restart separately when reload failed:\n{sec}"
        )
        if state == "enabled":
            assert "restart sigint101-power-notice.service" in sec, sec
        else:
            assert "--user restart sigint101-power-notice.service" not in b.calls()
        assert "Meshtastic LoRa defaults" in res.stdout
        assert "Stock Nomad pieces" in res.stdout
        assert "Hand-over hygiene" in res.stdout


def test_r5_f5_interrupted_enable_preserves_first_start_intent_and_respects_later_disable(
    box, tmp_path
):
    """F5: if provision.sh is interrupted after installing the user unit and during first-time
    `systemctl --user enable --now`, the durable pending marker is already on disk so the next
    run retries enable --now instead of treating the service as owner-disabled."""
    _setup_power_box(
        box,
        tmp_path,
        notice_unit_state="disabled",
        user_exists=True,
    )
    user_unit = box.home / ".config/systemd/user/sigint101-power-notice.service"
    pending = box.home / ".config/systemd/user/.sigint101-power-notice.enable-pending"

    # --check on a fresh box must never write the pending marker.
    chk = box.run("--check")
    assert chk.returncode == 0, chk.stdout + chk.stderr
    assert not pending.exists(), "--check must not create the pending marker"

    # Run 1: stub systemctl kills provision.sh mid-enable (before any post-failure fallback runs).
    _stub(
        box.bin / "systemctl",
        f'echo "systemctl $*" >> "{box.log}"\n'
        'case "$*" in\n'
        '  "get-default") echo graphical.target; exit 0 ;;\n'
        '  "is-enabled sigint101-power.service") echo "enabled"; exit 0 ;;\n'
        '  "--user is-enabled sigint101-power-notice.service") echo "disabled"; exit 1 ;;\n'
        '  "--user enable --now sigint101-power-notice.service")\n'
        '    kill -TERM "$PPID"\n'
        '    exit 143 ;;\n'
        '  *) exit 0 ;;\n'
        'esac\n',
    )
    r1 = box.run()
    assert r1.returncode != 0, "expected interrupted provision.sh to exit non-zero"
    assert user_unit.is_file(), "unit file should be installed before enable --now"
    assert pending.is_file(), "first-start pending marker must exist before enable --now runs"

    # Run 2: service is still disabled; provision.sh must retry enable --now and clear marker.
    box.log.write_text("", encoding="utf-8")
    _setup_power_box(
        box,
        tmp_path,
        notice_unit_state="disabled",
        user_exists=True,
    )
    r2 = box.run()
    assert r2.returncode == 0, r2.stdout + r2.stderr
    sec2 = _power_section(r2.stdout)
    assert "--user enable --now sigint101-power-notice.service" in box.calls(), (
        f"interrupted first-start was misread as owner-disabled:\n{sec2}\n{box.calls()}"
    )
    assert "turned off by the owner" not in sec2, sec2
    assert not pending.exists(), "pending marker should clear once enable --now succeeds"

    # Run 3: after a completed install, owner disables unit -> respected.
    box.log.write_text("", encoding="utf-8")
    r3 = box.run()
    assert r3.returncode == 0, r3.stdout + r3.stderr
    sec3 = _power_section(r3.stdout)
    assert "turned off by the owner" in sec3, sec3
    assert "--user enable --now sigint101-power-notice.service" not in box.calls()


BOOT_FLAG = "--with-boot-theme"
BOOT_HELP = f"{BOOT_FLAG}      apply the boot splash (engineering manager approval required)"
BOOT_SKIP = "not enabled (--with-boot-theme applies the boot splash)"
BOOT_CONFIG_WOULD = "disable the firmware rainbow splash (disable_splash=1)"
BOOT_CURSOR_WOULD = "hide the console cursor (vt.global_cursor_default=0)"
BOOT_WOULD = (
    "verify and back up the panel EDID in the boot image",
    "install Plymouth theme sigint",
    "set the default Plymouth theme, stage and verify the initramfs",
    "add splash and quiet to the kernel command line",
    BOOT_CONFIG_WOULD,
    BOOT_CURSOR_WOULD,
)
PANEL_VIDEO = "video=HDMI-A-1:e"
PANEL_EDID = "drm.edid_firmware=HDMI-A-1:edid/nomad-mpi5001.bin"
EDID_MEMBER = "usr/lib/firmware/edid/nomad-mpi5001.bin"
THEME_DIR = "usr/share/plymouth/themes/sigint"
THEME_FILES = ("sigint.plymouth", "sigint.script", "splash.png")
SYSTEM_THEME = "usr/local/share/sigint101/theme"
WALLPAPER_ASSET = REPO / "deploy/desktop/boot-theme-wallpaper.png"
KERNEL_RELEASE = "6.12.119+rpt-rpi-v8"
BOOT_MEMBERS = (EDID_MEMBER, f"{THEME_DIR}/sigint.script", f"{THEME_DIR}/splash.png")
EARLY_VC4_MARKER = "conf/conf.d/sigint101-early-vc4"
EARLY_VC4_MARKER_BYTES = b"# SIGINT 101 staged early vc4\n"
LOAD_LIST_MEMBER = "conf/modules"
VC4_MEMBER = f"usr/lib/modules/{KERNEL_RELEASE}/kernel/drivers/gpu/drm/vc4/vc4.ko"
PANEL_HOOK = "hooks/nomad-panel-edid"
STOCK_CMDLINE = (
    f"console=tty1 root=PARTUUID=0000ffff-02  rootfstype=ext4 {PANEL_VIDEO} {PANEL_EDID} rootwait"
)
CURSOR_TOKEN = "vt.global_cursor_default=0"
THEMED_CMDLINE = (STOCK_CMDLINE + f" splash quiet {CURSOR_TOKEN}\n").encode()
STOCK_BOOT_CONFIG = b"auto_initramfs=1\n"
THEMED_BOOT_CONFIG = b"auto_initramfs=1\n[all]\ndisable_splash=1\n"
CURRENT_ARCHIVE = "previous boot archive\n"
STAGED_ARCHIVE = "verified staged archive\n"
BOOT_REPLACEMENTS = {
    "initramfs8": STAGED_ARCHIVE.encode(), "cmdline.txt": THEMED_CMDLINE,
    "config.txt": THEMED_BOOT_CONFIG,
}
PREVIOUS_SELECTION = "[Daemon]\nTheme=previous\n"
CURRENT_REFUSAL = (
    "boot theme refused — panel EDID missing or unreadable in the current boot image; "
    "boot files unchanged"
)
CMDLINE_REFUSAL = (
    "boot theme refused — kernel command line lacks the panel EDID pin; boot files unchanged"
)
STAGED_REFUSAL = (
    "boot theme refused — staged initramfs lacks the panel EDID or the sigint theme; "
    "boot files unchanged"
)
SWAP_REFUSAL = (
    "boot theme refused — the swapped boot image did not keep the panel EDID; "
    "previous boot image, command line and theme selection restored"
)
ROLLBACK_REFUSAL = "boot theme rollback incomplete — do not reboot; use the retained backup"

# File tools operate on the box. Boot tools model their OS boundary without running on the host.
_BOOT_BOUNDARY = r"""
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

spec = json.loads(Path(os.environ["BOOT_BOUNDARY_SPEC"]).read_text())
command = Path(sys.argv[0]).name
args = sys.argv[1:]
box = Path(spec["box"])
live = Path(spec["root"]) / "boot/firmware/initramfs8"
cmdline = live.with_name("cmdline.txt")
config = live.with_name("config.txt")
firmware_originals = {live: spec["current"].encode().hex(), cmdline: spec["cmdline"],
                      config: spec["config"]}
selection = Path(spec["root"]) / "etc/plymouth/plymouthd.conf"
fault = spec["fault"]
trace = Path(spec["trace"])
durability = spec["durability"]
boot_fs = live.parent
recovery_fs = Path(spec["root"]) / "var"


def record(*event):
    with trace.open("a") as log:
        log.write(json.dumps(event) + "\n")


def events():
    return [json.loads(line) for line in trace.read_text().splitlines()]


def reject(detail):
    record("unexpected", command, *args, detail)
    sys.exit("unexpected boot test boundary: " + detail)


def fail(reason, status=1):
    record("fault", reason)
    print(reason, file=sys.stderr)
    sys.exit(status)


def confined(value):
    path = Path(value).resolve()
    if not path.is_relative_to(box):
        reject("path is outside the throwaway box: " + value)
    return path


def saved(path):
    body = path.read_bytes()
    return [
        str(p) for p in box.rglob("*")
        if p != path and not p.is_symlink() and p.is_file()
        and p.stat().st_size == len(body) and p.read_bytes() == body
    ]


def inode(path):
    info = path.stat()
    return [info.st_dev, info.st_ino]


def provision_group():
    group = os.getpgrp()
    if group != os.getsid(0) or os.environ.get("BOOT_BOUNDARY_DEDICATED") != "1":
        reject("expected a dedicated provision process group")
    return group


def held_open(identity):
    if identity is None:
        return False
    group = provision_group()
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():
            continue
        try:
            if os.getpgid(int(proc.name)) != group:
                continue
            for fd in (proc / "fd").iterdir():
                try:
                    if inode(fd) == identity:
                        return True
                except FileNotFoundError:
                    continue
        except (FileNotFoundError, ProcessLookupError):
            continue
    return False


def list_members(phase, members):
    long = spec["long_listing"] == phase
    if durability or spec["long_listing"]:
        record("archive-list", phase, "long" if long else "short")
    record("archive-members", phase, members)
    print(*members, sep="\n")
    if long:
        # Keep the EDID first and force the real printf to write well past pipe capacity.
        for i in range(100_000):
            print(f"usr/lib/modules/kernel/drivers/fixture/member-{i:06d}.ko")
        sys.stdout.flush()
        record("archive-list-complete", phase)


def observe_config(conf):
    inputs = {}
    for name in (*spec["initramfs_files"], spec["marker"].removeprefix("conf/")):
        path = confined(str(conf / name))
        if not path.is_relative_to(conf):
            reject("alternate config input must be inside the copy: " + name)
        if path.is_file():
            inputs[name] = {"bytes": path.read_bytes().hex(),
                            "executable": bool(path.stat().st_mode & 0o111)}
    record("alternate-config", str(conf), inputs)
    return inputs


def candidate_members(phase):
    built = json.loads(confined(spec["built_members"]).read_text())
    members = built["members"]
    defect = spec["early_defect"]
    if defect and defect["phase"] == phase:
        # The legacy build has no alternate inputs. Only the targeted fault fixture
        # supplies early members for that readback, independently of what it built.
        if not built["alternate"]:
            members.extend(defect["legacy_members"])
        members = [m for m in members if m != defect["member"]]
        if defect["decoy"]:
            members.append(defect["decoy"])
    return members


def save_recovery_sync(path, filesystem=False, data_only=False):
    # /var models the recovery filesystem, distinct from the firmware partition even
    # though both fixture paths have the same host st_dev. File data follows the inode
    # across rename. Directory entries only survive a namespace or filesystem barrier.
    if filesystem:
        paths = [recovery_fs, *recovery_fs.rglob("*")]
    else:
        paths = [path] if path.is_relative_to(recovery_fs) else []
    for p in paths:
        if p.is_symlink():
            continue
        if p.is_file():
            record("recovery-data", inode(p), p.read_bytes().hex())
        elif p.is_dir() and not data_only:
            record("recovery-namespace", inode(p), {
                q.name: [inode(q), q.is_dir()] for q in p.iterdir() if not q.is_symlink()
            })


def durable_recovery():
    data, namespaces = {}, {}
    for event in events():
        if event[0] == "recovery-data":
            data[tuple(event[1])] = event[2]
        elif event[0] == "recovery-namespace":
            namespaces[tuple(event[1])] = event[2]

    def reachable(directory, identity):
        for name, (child, is_dir) in namespaces.get(tuple(identity), {}).items():
            path = directory / name
            yield str(path), [is_dir, data.get(tuple(child)), child]
            if is_dir:
                yield from reachable(path, child)

    return dict(reachable(recovery_fs, inode(recovery_fs)))


def pending_renames():
    pending = {}
    for event in events():
        if event[0] == "firmware-rename":
            pending[event[1]] = event[2]
        elif event[0] == "boot-barrier":
            pending.pop(event[1], None)
    return pending


def boot_barrier(targets):
    pending = pending_renames()
    already_failed = any(e[0] == "boot-barrier-error" for e in events())
    for target, swap in pending.items():
        initial = firmware_originals[Path(target)]
        if (Path(target).name == spec["barrier_error"] and swap["old"] == initial
                and swap["replacement"] != initial and not already_failed
                and (not targets or any(p == boot_fs or p in firmware_originals for p in targets))):
            pinned = held_open(swap["replaced_inode"])
            record("boot-barrier-error", target, pinned)
            fail("boot-filesystem sync failed after renaming " + Path(target).name)
    for target, swap in pending.items():
        record("boot-barrier", target, held_open(swap["replaced_inode"]))


def firmware_rename(real, src, dst):
    identity = inode(dst) if dst.is_file() else None
    old = dst.read_bytes().hex() if identity else None
    replacement = src.read_bytes().hex()
    pinned = held_open(identity)
    sibling_synced = ["synced-sibling", str(src), replacement] in events()
    recovery = durable_recovery()
    status = subprocess.call([real, *args])
    if status != 0:
        sys.exit(status)
    if src.exists() or dst.read_bytes().hex() != replacement:
        reject("the real rename did not publish the replacement sibling")
    record("firmware-rename", str(dst), {
        "source": str(src), "old": old, "replacement": replacement,
        "replaced_inode": identity, "pinned": pinned and held_open(identity),
        "sibling_synced": sibling_synced,
        "recovery": recovery,
    })
    if dst.name == spec["cut_after"]:
        # A single cut occurs now. Freeze the projected disk before killing the group.
        # A prior dirty rename is not allowed to become the baseline for this swap.
        boot = {}
        for target, swap in pending_renames().items():
            if target != str(dst) or not swap["pinned"] or not swap["sibling_synced"]:
                boot[target] = None
            else:
                boot[target] = swap["replacement" if spec["rename_lands"] else "old"]
        record("power-cut", str(dst), boot, recovery)
        os.killpg(provision_group(), signal.SIGKILL)
    if root_call:
        record("root-owned", str(dst))
    sys.exit(0)


root_call = os.environ.get("BOOT_BOUNDARY_ROOT") == "1"
if durability and not trace.stat().st_size:
    save_recovery_sync(recovery_fs, filesystem=True)  # the fixture's pre-run disk
record(command, *args)
if command == "sudo":
    while args and args[0] in ("-n", "--"):
        args.pop(0)
    root_call = True
    if args[:2] == ["-u", "learner"]:
        args = args[2:]
        root_call = False
        if args and args[0] == "--":
            args.pop(0)
    while args and "=" in args[0] and not args[0].startswith("/"):
        name, value = args.pop(0).split("=", 1)
        os.environ[name] = value
    if args == ["true"]:
        sys.exit(0)
    tool = Path(args[0]).name if args else ""
    if tool not in spec["sudo_tools"]:
        reject("command not allowed under sudo")
    os.environ["BOOT_BOUNDARY_ROOT"] = "1" if root_call else "0"
    os.execv(str(box / "bin" / tool), [tool, *args[1:]])

if command == "uname":
    if args not in (["-m"], ["-r"]):
        reject("expected uname -m or -r")
    print(spec["release"] if args == ["-r"] else "aarch64")
elif command == "plymouth-set-default-theme":
    if args != ["sigint"] or not root_call:
        reject("expected privileged theme selection without -R")
    for path in (*firmware_originals, selection):
        if path.is_file():
            for backup in saved(path):
                record("backup-before-selection", str(path), backup)
    selection.write_text("[Daemon]\nTheme=sigint\n")
elif command == "mkinitramfs":
    alternate = len(args) == 5 and args[2] == "-d"
    if (not (len(args) == 3 or alternate) or args[0] != "-o"
            or args[-1] != spec["release"] or not root_call):
        reject("expected privileged mkinitramfs -o STAGE [-d CONF] followed by uname -r")
    stage = confined(args[1])
    if stage in (live, live.with_name("initramfs_2712")) or stage.name.startswith("initrd.img-"):
        reject("rebuild output must not be an active boot image")
    members = spec["members"].copy()
    if alternate:
        scratch = Path(spec["scratch"])
        conf = confined(args[3])
        if (not stage.parent.is_relative_to(scratch) or stage.parent == scratch
                or not conf.is_relative_to(stage.parent) or conf == stage.parent
                or not conf.is_dir()):
            reject("alternate config must be a directory under the scratch stage")
        inputs = observe_config(conf)
        hook = inputs.get(spec["panel_hook"])
        if hook != {"bytes": spec["initramfs_files"][spec["panel_hook"]], "executable": True}:
            members.remove(spec["edid"])
        if "modules" in inputs:
            members.append("conf/modules")
            modules = bytes.fromhex(inputs["modules"]["bytes"])
            if any(line.split()[:1] == [b"vc4"] for line in modules.splitlines()):
                members.append(spec["vc4_member"])
        if spec["marker"].removeprefix("conf/") in inputs:
            members.append(spec["marker"])
    for name in spec["theme_files"]:
        installed = Path(spec["theme_dir"]) / name
        source = box / "home/sigint-101/deploy/desktop/plymouth/sigint" / name
        if (not installed.is_file() or not source.is_file()
                or installed.read_bytes() != source.read_bytes()):
            reject("rebuild started before the theme was installed: " + name)
    if fault == "mkinitramfs-error":
        fail(fault)
    if fault == "staged-disk-full":
        stage.write_text("partial staged archive\n")
        fail(fault)
    stage.write_text(spec["staged"])
    confined(spec["built_members"]).write_text(json.dumps({
        "members": members, "alternate": alternate,
    }))
elif command == "lsinitramfs":
    if len(args) != 1:
        reject("expected one archive pathname")
    archive = confined(args[0])
    if archive == live:
        if durability and not archive.is_file():
            fail("live boot archive is unreadable")
        if archive.read_text() == spec["current"]:
            if fault == "live-unreadable":
                fail(fault)
            if fault != "live-edid-missing":
                list_members("current", spec["current_members"])
        elif archive.read_text() == spec["staged"]:
            if fault in ("swapped-unreadable", "rollback-incomplete"):
                fail("swapped-unreadable")
            list_members("published", candidate_members("published"))
        else:
            reject("live listing did not read the old or the staged bytes")
    else:
        builds = [e for e in events() if e[0] == "mkinitramfs"]
        if (not builds or archive != confined(builds[-1][2]) or not archive.is_file()
                or archive.read_text() != spec["staged"]):
            reject("listing did not read the staged archive")
        if any(p.read_bytes().hex() != body for p, body in firmware_originals.items()):
            reject("live boot files changed before staged verification")
        missing = ("staged-edid-missing", "staged-script-missing", "staged-splash-missing")
        members = dict(zip(missing, spec["members"]))
        omit = spec["edid"] if fault == "staged-edid-decoy" else members.get(fault)
        listing = [member for member in candidate_members("staged") if member != omit]
        if fault == "staged-edid-decoy":
            listing.insert(0, "usr/share/doc/" + Path(spec["edid"]).name)
        list_members("staged", listing)
elif command == "sync":
    if any(a.startswith("-") and a not in ("--", "-d", "--data", "-f", "--file-system")
           for a in args):
        reject("unexpected sync option")
    if durability:
        targets = [confined(a) for a in args if not a.startswith("-")]
        whole_fs = any(a in ("-f", "--file-system") for a in args)
        data_only = any(a in ("-d", "--data") for a in args)
        if not targets or (whole_fs and any(p.is_relative_to(boot_fs) for p in targets)):
            boot_barrier(targets)
        if not targets or (whole_fs and any(
            p.is_relative_to(Path(spec["root"])) and not p.is_relative_to(boot_fs)
            for p in targets
        )):
            save_recovery_sync(recovery_fs, filesystem=True)
        else:
            for path in targets:
                save_recovery_sync(path, data_only=data_only)
    for path in (confined(a) for a in args if not a.startswith("-")):
        if path.parent == live.parent and path.is_file() and path not in firmware_originals:
            record("synced-sibling", str(path), path.read_bytes().hex())
        if (fault == "interrupted-before-swap" and path.parent == live.parent and path != live
                and path.is_file() and path.read_text() == spec["staged"]):
            fail(fault, 143)
elif command in spec["file_tools"]:
    paths = [confined(a) for a in args if a.startswith("/") and a != "/dev/null"]
    if command in ("cp", "mv", "install", "ln") and len(paths) >= 2:
        src, dst = paths[-2:]
        if dst == live.with_name("initramfs_2712") or dst.name.startswith("initrd.img-"):
            reject("attempt to write an unrelated boot image")
        if command == "ln" and dst.is_relative_to(live.parent):
            reject("links cannot publish onto FAT")
        if fault == "backup-disk-full" and command in ("cp", "install") and live in paths[:-1]:
            fail(fault)
        if (fault == "rollback-incomplete" and dst == live and src.is_file()
                and src.read_text() == spec["current"]):
            fail("restore-blocked")
    if command == "install":
        # Emulate root ownership without requiring the pytest runner to be UID 0.
        for short, long, uid in (("-o", "--owner", os.getuid()), ("-g", "--group", os.getgid())):
            for i, arg in enumerate(args):
                if arg in (short, long) and args[i + 1] in ("root", "0") and root_call:
                    args[i + 1] = str(uid)
                if arg in (long + "=root", long + "=0") and root_call:
                    args[i] = f"{long}={uid}"
    if command == "chown":
        if not root_call or not any(a in ("root", "root:root", "0", "0:0") for a in args):
            reject("expected privileged chown to root")
        for path in paths:
            record("root-owned", str(path))
        sys.exit(0)
    real = spec["file_tools"][command]
    if durability and command == "mv" and len(paths) >= 2 and dst in firmware_originals:
        firmware_rename(real, src, dst)
    if durability and command in ("cp", "install", "mv") and len(paths) >= 2 and src.is_file():
        # Keep provenance for old bytes even if recovery stages a copy before publishing it.
        originals = [*(bytes.fromhex(body) for body in firmware_originals.values()),
                     b"[Daemon]\nTheme=previous\n"]
        if src.stat().st_size in {len(body) for body in originals}:
            body = src.read_bytes()
            if body in originals:
                record("recovery-copy", str(src), str(dst), body.hex())
    if command == "stat" and paths and ["root-owned", str(paths[-1])] in events():
        args = [a.replace("%u", "0").replace("%g", "0").replace("%U", "root").replace("%G", "root")
                if "%" in a else a for a in args]
    if command in ("cp", "mv", "install", "tee") and root_call:
        status = subprocess.call([real, *args])
        if status == 0 and paths:
            dest = paths[-1]
            sources = paths[:-1]
            if command == "install" and "-t" in args:
                dest = confined(args[args.index("-t") + 1])
                sources = [path for path in paths if path != dest]
            outputs = [dest / p.name for p in sources] if dest.is_dir() else [dest]
            for output in outputs:
                if output.is_file():
                    record("root-owned", str(output))
        sys.exit(status)
    os.execv(real, [real, *args])
else:
    reject("forbidden tool")
"""


class BootThemeBox:
    """A ProvisionBox with the real scripts' system paths relocated into its throwaway root."""

    def __init__(self, box, tmp_path, *, fault="", cmdline=STOCK_CMDLINE,
                 config=STOCK_BOOT_CONFIG, selection=True, long_listing="", durability=False):
        import json
        import sys

        self.box = box
        self.durability = durability
        self.root = box.root
        self.workspace = tmp_path
        self.scratch = tmp_path / "scratch"
        self.scratch.mkdir()
        self.trace = tmp_path / "boot-calls.jsonl"
        self.trace.touch()
        self.live = self.root / "boot/firmware/initramfs8"
        self.cmdline = self.live.with_name("cmdline.txt")
        self.config = self.live.with_name("config.txt")
        self.selection = self.root / "etc/plymouth/plymouthd.conf"
        self.wallpaper = self.root / SYSTEM_THEME / "wallpaper.png"
        self.initramfs_conf = self.root / "etc/initramfs-tools"
        initramfs_files = {
            "modules": b"# Local module requests\nfixture_other\n",
            "initramfs.conf": b"MODULES=dep\n",
            "conf.d/local-panel": b"# Local panel configuration\n",
            PANEL_HOOK: b"#!/bin/sh\n# Panel EDID hook stand-in\nexit 0\n",
        }
        self.cmdline_before = (cmdline + "\n").encode()
        self.config_before = config
        self.selection_before = PREVIOUS_SELECTION.encode() if selection else None
        self.unrelated = {
            self.live.with_name("initramfs_2712"): b"unused Pi 5 archive\n",
            self.root / "boot" / f"initrd.img-{KERNEL_RELEASE}": b"unused root archive\n",
            self.root / "boot/initrd.img-other": b"other unused root archive\n",
            self.root / "boot/firmware/kernel8.img": b"firmware loads this kernel\n",
            self.initramfs_conf / PANEL_HOOK: initramfs_files[PANEL_HOOK],
        }
        init_files = {
            **self.unrelated,
            **{self.initramfs_conf / name: data for name, data in initramfs_files.items()},
            self.live: CURRENT_ARCHIVE.encode(),
            self.cmdline: self.cmdline_before,
            self.config: self.config_before,
            self.selection: self.selection_before,
            self.root / "etc/os-release": b"VERSION_CODENAME=bookworm\n",
            self.root / "etc/lightdm/lightdm.conf": b"autologin-user=learner\n",
            self.root / "var/lib/systemd/linger/learner": b"",
            self.root / "usr/bin/tcpdump": b"tcpdump stand-in\n",
            box.home / ".cache/sigint101/install.lock": b"",
        }

        def relocate(source):
            # Builtin reads/redirections are isolated too. Archive members have no leading slash.
            source = source.replace('PATH="$PATH:/usr/local/sbin:/usr/sbin:/sbin"', "")
            return re.sub(
                r"""(?<![\w./$}])/(?:boot|etc|run|var|usr/local|usr/share/plymouth|usr/bin/tcpdump|tmp)(?=[/"'\s:;]|$)""",
                lambda match: str(self.scratch if match[0] == "/tmp" else self.root / match[0][1:]),
                source,
            )

        script_text = relocate(PROVISION.read_text(encoding="utf-8"))
        [caps_hook] = re.findall(r"^APT_CAPS_HOOK='([^']*)'", script_text, flags=re.MULTILINE)
        init_files[self.root / "etc/apt/apt.conf.d/80-sigint101-tcpdump-caps"] = (
            caps_hook + "\n"
        ).encode()
        for path, data in init_files.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            if data is not None:
                path.write_bytes(data)
        (self.initramfs_conf / PANEL_HOOK).chmod(0o755)
        (box.home / ".cache/sigint101").chmod(0o700)
        _install_tree(box)
        box.set_node("v22.0.0")
        _stub(box.bin / "getent", 'echo "sigint101-capture:x:990:"')
        _stub(box.bin / "dpkg-statoverride",
              f'echo "root sigint101-capture 750 {self.root}/usr/bin/tcpdump"')
        _stub(box.bin / "getcap", 'echo "$1 cap_net_admin,cap_net_raw=eip"')
        _stub(box.bin / "id", 'case "$1" in\n'
              '  -u) if [[ "$BOOT_BOUNDARY_ROOT" == 1 ]]; then echo 0; else echo 1000; fi ;;\n'
              '  -un) echo learner ;;\n'
              '  -nG) echo "learner dialout plugdev sigint101-capture" ;;\n'
              '  *) exit 2 ;;\nesac')
        for tool in ("gsettings", "fc-cache", "pkill", "pcmanfm"):
            _stub(box.bin / tool, f'echo "{tool} $*" >> "{box.log}"')
        _stub(box.bin / "pgrep", "exit 1")
        _stub(box.bin / "fc-list", 'printf "%s\\n" "PT Mono" "DejaVu Sans Mono"')

        checkout = box.home / "sigint-101"
        self.script = checkout / "deploy/provision.sh"
        self.script.write_text(script_text, encoding="utf-8")
        desktop = checkout / "deploy/desktop"
        shutil.copytree(REPO / "deploy/desktop", desktop)
        self.desktop_script = desktop / "apply-theme.sh"
        self.desktop_script.write_text(
            relocate(self.desktop_script.read_text(encoding="utf-8")), encoding="utf-8",
        )
        shutil.copytree(REPO / "sigint101/static/fonts", checkout / "sigint101/static/fonts")

        files = ("chmod", "cp", "install", "ln", "mkdir", "mktemp", "mv", "rm", "sed", "stat",
                 "tee", "touch")
        file_tools = {name: shutil.which(name, path="/usr/bin:/bin") for name in files}
        for name in ("bash", "head", "tr", "diff", "find", "realpath", "test"):
            path = shutil.which(name, path="/usr/bin:/bin")
            assert path, f"host lacks {name}, needed for the boot-theme test box"
            (box.bin / name).symlink_to(path)
        assert all(file_tools.values()), file_tools
        tools = ("lsinitramfs", "mkinitramfs", "plymouth-set-default-theme", "sync", "uname")
        forbidden = ("apt", "apt-get", "reboot", "shutdown", "update-initramfs")
        driver = tmp_path / "boot-boundary"
        driver.write_text(f"#!{sys.executable}\n" + _BOOT_BOUNDARY, encoding="utf-8")
        driver.chmod(0o755)
        for name in (*files, *tools, *forbidden, "chown", "sudo"):
            link = box.bin / name
            link.unlink(missing_ok=True)
            link.symlink_to(driver)
        spec = self.boundary_spec = tmp_path / "boot-spec.json"
        spec.write_text(json.dumps({
            "box": str(tmp_path),
            "root": str(self.root),
            "trace": str(self.trace),
            "scratch": str(self.scratch),
            "built_members": str(tmp_path / "boot-built-members.json"),
            "current": CURRENT_ARCHIVE,
            "staged": STAGED_ARCHIVE,
            "cmdline": self.cmdline_before.hex(),
            "config": self.config_before.hex(),
            "edid": EDID_MEMBER,
            "current_members": [EDID_MEMBER],
            "initramfs_files": {name: body.hex() for name, body in initramfs_files.items()},
            "panel_hook": PANEL_HOOK,
            "marker": EARLY_VC4_MARKER,
            "vc4_member": VC4_MEMBER,
            "early_defect": None,
            "theme_dir": str(self.root / THEME_DIR),
            "theme_files": THEME_FILES,
            "members": BOOT_MEMBERS,
            "release": KERNEL_RELEASE,
            "fault": fault,
            "long_listing": long_listing,
            "durability": durability,
            "cut_after": "",
            "rename_lands": False,
            "barrier_error": "",
            "file_tools": file_tools,
            "sudo_tools": [*files, *tools, *forbidden, "bash", "cat", "chown", "cmp", "test"],
        }), encoding="utf-8")
        box.env.update(BOOT_BOUNDARY_SPEC=str(spec), TMPDIR=str(self.scratch))

    def set_boundary(self, **options):
        import json

        spec = json.loads(self.boundary_spec.read_text())
        self.boundary_spec.write_text(json.dumps({**spec, **options}))

    def run(self, *args, script=None, trace_shell=False):
        bash = [BASH, "-x"] if trace_shell else [BASH]
        env = self.box.env
        if self.durability:
            env = {**env, "BOOT_BOUNDARY_DEDICATED": "1"}
        return subprocess.run(
            [*bash, str(script or self.script), *args], env=env, cwd=self.workspace,
            capture_output=True, text=True, timeout=30,
            start_new_session=self.durability,
        )

    def archive_listing(self):
        return subprocess.run(
            [self.box.bin / "lsinitramfs", self.live], env=self.box.env, cwd=self.workspace,
            capture_output=True, text=True, timeout=30,
        )

    def materialize_cut(self, boot, recovery):
        # The SIGKILL already happened. Discard volatile entries and bytes without
        # touching an already-durable copy or restoring from a test-owned backup.
        for name, body in boot.items():
            path = Path(name)
            if body is None:
                path.unlink()
            elif path.read_bytes().hex() != body:
                path.write_bytes(bytes.fromhex(body))
        tree = self.root / "var"
        for path in sorted(tree.rglob("*"), key=lambda p: -len(p.parts)):
            if str(path) not in recovery:
                path.rmdir() if path.is_dir() else path.unlink()
        for name, (is_dir, data, _) in sorted(recovery.items()):
            path = Path(name)
            if is_dir:
                path.mkdir(exist_ok=True)
            else:
                body = bytes.fromhex(data or "")
                if not path.exists() or path.read_bytes() != body:
                    path.write_bytes(body)

    def events(self):
        import json

        return [tuple(json.loads(line)) for line in self.trace.read_text().splitlines()]

    def clear_calls(self):
        self.trace.write_text("")
        self.box.log.write_text("")

    def assert_safe_calls(self):
        forbidden = {"apt", "apt-get", "reboot", "shutdown", "update-initramfs", "unexpected"}
        assert not [e for e in self.events() if e[0] in forbidden]
        assert not re.search(r"^(install\.sh|chromium|bootstrap) ", self.box.calls(), re.MULTILINE)
        assert all(p.read_bytes() == original for p, original in self.unrelated.items())

    def snapshot(self):
        return {
            str(p): (p.read_bytes() if p.is_file() else None, stat.S_IMODE(p.stat().st_mode))
            for tree in (self.root, self.box.home)
            for p in tree.rglob("*")
        }


def _boot_theme_output(result):
    # The step follows the kiosk and precedes power. Its section heading is not part of the spec.
    kiosk = result.stdout.partition("\n==> Boot service,")[2]
    following = kiosk.partition("\n==> ")[2]
    if following.startswith("Low-battery power watcher"):
        return []
    return following.partition("\n==> Low-battery power watcher")[0].splitlines()[1:]


def _boot_kiosk_verdict(result):
    section = result.stdout.partition("\n==> Boot service,")[2].partition("\n==> ")[0]
    [verdict] = [line for line in section.splitlines()[1:] if line.strip()]
    return verdict


def _would_lines(lines):
    return [line.removeprefix("  would  ") for line in lines if line.startswith("  would  ")]


def _boot_would_lines(result):
    return _would_lines(_boot_theme_output(result))


def _wallpaper_would_lines(result):
    return [line for line in _would_lines(result.stdout.splitlines())
            if re.match(r"install\b.*\bwallpaper\b", line)]


def _assert_preview(boot, result, before):
    assert boot.snapshot() == before, "preview altered the system or HOME"
    boot.assert_safe_calls()
    assert not [e for e in boot.events() if e[0] in {
        "sudo", "mkinitramfs", "plymouth-set-default-theme", "sync",
    }]
    assert result.returncode == 0, f"boot preview should accept {BOOT_FLAG}: {result.stderr}"
    wallpaper = _wallpaper_would_lines(result)
    assert len(wallpaper) == 1, result.stdout
    assert [line for line in _boot_would_lines(result) if line not in wallpaper] == list(
        BOOT_WOULD
    ), result.stdout
    would = _would_lines(result.stdout.splitlines())
    assert would.index(BOOT_WOULD[-1]) < would.index(wallpaper[0]), result.stdout


def test_boot_theme_is_opt_in_and_previews_in_order_without_writing(box, tmp_path):
    boot = BootThemeBox(box, tmp_path)
    before = boot.snapshot()
    stock = []
    for args in (("--check",), ()):
        boot.clear_calls()
        result = boot.run(*args, trace_shell=True)
        assert result.returncode == 0, result.stdout + result.stderr
        wallpaper = _wallpaper_would_lines(result)
        assert not [line for line in _boot_would_lines(result) if line not in wallpaper]
        if args:
            assert boot.snapshot() == before, "plain preview altered the system or HOME"
        else:
            assert not (boot.root / THEME_DIR).exists()
            assert boot.selection.read_bytes() == boot.selection_before
            assert boot.live.read_bytes() == CURRENT_ARCHIVE.encode()
            assert boot.cmdline.read_bytes() == boot.cmdline_before
            assert boot.config.read_bytes() == boot.config_before
        boot.assert_safe_calls()
        assert not [e for e in boot.events() if e[0] in {
            "lsinitramfs", "mkinitramfs", "plymouth-set-default-theme", "sync",
        } or e == ("uname", "-r") or any(str(boot.live.parent) in a for a in e[1:])]
        # Bash's own file tests never reach PATH, so check its trace for boot-directory probes.
        probes = r"^\++ (?:\[{1,2}|test|stat|cat|ls|grep|cmp|readlink|find)\s+.*"
        boot_path = re.escape(str(boot.root / "boot"))
        assert not re.search(probes + boot_path, result.stderr, re.MULTILINE)
        stock.append(result)

    assert (len(_wallpaper_would_lines(stock[0])), boot.wallpaper.is_file()) == (1, True), (
        "plain preview must list the wallpaper install and plain apply must create it"
    )
    _assert_root_owned_asset(boot.wallpaper, WALLPAPER_ASSET, boot.events())
    help_result = boot.run("--help")
    assert help_result.returncode == 0
    assert BOOT_HELP in [line.strip() for line in help_result.stdout.splitlines()]
    for result in stock:
        lines = [line for line in _boot_theme_output(result) if line.startswith("  skip   ")]
        assert lines == [f"  skip   {BOOT_SKIP}"]

    # Run the flagged preview with the wallpaper install still pending.
    boot.wallpaper.unlink()
    boot.clear_calls()
    before = boot.snapshot()
    _assert_preview(boot, boot.run("--check", BOOT_FLAG), before)


def _boot_moves(events, destination):
    return [event for event in events if event[0] == "mv" and event[-1] == str(destination)]


def _assert_atomic_boot_publish(events, destination, body):
    assert destination.read_bytes() == body, f"wrong bytes published to {destination.name}"
    [move] = _boot_moves(events, destination)
    sibling = Path(move[-2])
    assert sibling != destination and sibling.parent == destination.parent
    sync = ("synced-sibling", str(sibling), body.hex())
    assert sync in events[:events.index(move)], f"{destination.name} replaced before sync"
    return events.index(move)


def _assert_root_owned_asset(path, source, events):
    assert path.is_file() and path.read_bytes() == source.read_bytes()
    assert stat.S_IMODE(path.stat().st_mode) == 0o644
    assert ("root-owned", str(path)) in events, f"{path.name} was not installed as root"


def _assert_alternate_build(boot, events, build, observation):
    _, conf, _ = observation
    assert build == ("mkinitramfs", "-o", build[2], "-d", conf, KERNEL_RELEASE)
    assert events.index(("uname", "-r")) < events.index(build) < events.index(observation)
    stage = Path(build[2]).parent
    assert stage.is_relative_to(boot.scratch) and stage != boot.scratch
    assert Path(conf).is_relative_to(stage) and Path(conf) != stage


def _archive_members(events, phase):
    [members] = [e[2] for e in events if e[:2] == ("archive-members", phase)]
    return set(members)


def _assert_boot_apply(boot, result, expected_cmdline):
    assert result.returncode == 0, f"authorized boot theme apply should succeed: {result.stderr}"
    boot.assert_safe_calls()
    events = boot.events()
    select = ("plymouth-set-default-theme", "sigint")
    assert [e for e in events if e[0] == select[0]] == [select]
    [build] = [e for e in events if e[0] == "mkinitramfs"]
    assert build[:2] == ("mkinitramfs", "-o") and (
        build[3:] == (KERNEL_RELEASE,)
        or (len(build) == 6 and build[3] == "-d" and build[4] and build[5] == KERNEL_RELEASE)
    )
    assert events.index(("uname", "-r")) < events.index(build)
    staged = Path(build[2])
    assert staged != boot.live
    live_list = ("lsinitramfs", str(boot.live))
    stage_list = ("lsinitramfs", str(staged))
    publish = _assert_atomic_boot_publish(events, boot.live, STAGED_ARCHIVE.encode())
    assert events.index(live_list) < events.index(select) < events.index(build)
    assert events.index(build) < events.index(stage_list) < publish
    assert live_list in events[publish + 1:], "the booted filename was not verified after mv"
    verified_live = events.index(live_list, publish + 1)
    _assert_atomic_boot_publish(events, boot.cmdline, expected_cmdline)
    _assert_atomic_boot_publish(events, boot.config, THEMED_BOOT_CONFIG)
    assert boot.selection.read_text() == "[Daemon]\nTheme=sigint\n"

    previous = {
        boot.live: CURRENT_ARCHIVE.encode(),
        boot.cmdline: boot.cmdline_before,
        boot.config: boot.config_before,
        boot.selection: boot.selection_before,
    }
    for path, body in previous.items():
        backups = [Path(e[2]) for e in events if e[:2] == ("backup-before-selection", str(path))]
        assert any(p.is_file() and p.read_bytes() == body for p in backups), (
            f"no retained backup of {path.name} from before selection"
        )
    desktop = REPO / "deploy/desktop"
    assets = {
        boot.root / THEME_DIR / name: desktop / "plymouth/sigint" / name for name in THEME_FILES
    }
    assets[boot.wallpaper] = WALLPAPER_ASSET
    for path, source in assets.items():
        _assert_root_owned_asset(path, source, events)
    assert verified_live < events.index(("root-owned", str(boot.wallpaper)))


@pytest.mark.parametrize("existing,append", [
    ("", f" splash quiet {CURSOR_TOKEN}"),
    (" splash", f" quiet {CURSOR_TOKEN}"),
    (" quiet", f" splash {CURSOR_TOKEN}"),
    (f" {CURSOR_TOKEN}", " splash quiet"),
], ids=["neither", "already-splash", "already-quiet", "already-cursor"])
def test_boot_theme_apply_stages_then_publishes_only_the_verified_image(
    box, tmp_path, existing, append,
):
    original = STOCK_CMDLINE + existing
    boot = BootThemeBox(box, tmp_path, cmdline=original)
    _assert_boot_apply(boot, boot.run(BOOT_FLAG), (original + append + "\n").encode())
    assert boot.cmdline.read_text().split().count(CURSOR_TOKEN) == 1


@pytest.mark.parametrize("original,expected", [
    (STOCK_BOOT_CONFIG, THEMED_BOOT_CONFIG),
    (b"auto_initramfs=1", THEMED_BOOT_CONFIG),
    (THEMED_BOOT_CONFIG, THEMED_BOOT_CONFIG),
    (b"auto_initramfs=1\ndisable_splash=1\n", b"auto_initramfs=1\ndisable_splash=1\n"),
], ids=["append", "missing-newline", "already-all", "already-unsectioned"])
def test_boot_theme_ensures_firmware_splash_is_disabled(box, tmp_path, original, expected):
    boot = BootThemeBox(box, tmp_path, config=original)
    original_stat = boot.config.stat()
    result = boot.run(BOOT_FLAG)
    boot.assert_safe_calls()
    assert result.returncode == 0, result.stdout + result.stderr
    assert boot.config.read_bytes() == expected
    if original == expected:
        assert not _boot_moves(boot.events(), boot.config)
        assert boot.config.stat().st_ino == original_stat.st_ino
        assert boot.config.stat().st_mtime_ns == original_stat.st_mtime_ns
    assert boot.cmdline.read_bytes() == THEMED_CMDLINE


def test_boot_theme_refuses_conflicting_firmware_splash_setting(box, tmp_path):
    boot = BootThemeBox(box, tmp_path, config=b"auto_initramfs=1\n[pi5]\ndisable_splash=0\n")
    originals = _boot_originals(boot)
    result = boot.run(BOOT_FLAG)
    boot.assert_safe_calls()

    assert result.returncode != 0, "an uncommented disable_splash=0 must refuse before boot writes"
    messages = [line.strip().removeprefix("provision: ")
                for line in (result.stdout + "\n" + result.stderr).splitlines()]
    assert (
        "boot theme refused — config.txt sets disable_splash to another value; boot files unchanged"
    ) in messages
    for path, (body, _) in originals.items():
        assert path.read_bytes() == body
    assert not [e for e in boot.events() if e[0] in {"plymouth-set-default-theme", "mkinitramfs"}
                or (e[0] in {"cp", "install", "mv", "rm", "sed", "tee", "touch"}
                    and any(e[-1] == str(path) for path in originals))]


def test_boot_theme_backs_up_firmware_config(box, tmp_path):
    boot = BootThemeBox(box, tmp_path)
    result = boot.run(BOOT_FLAG)
    boot.assert_safe_calls()
    assert result.returncode == 0, result.stdout + result.stderr
    [backup] = [p for p in (boot.root / "var/backups/sigint101-boot-theme").iterdir() if p.is_dir()]
    saved = backup / "config.txt"
    assert saved.is_file(), "config.txt is missing from the boot transaction backup"
    assert saved.read_bytes() == boot.config_before


@pytest.mark.parametrize("modules,append,module_member", [
    (b"# vc4 is optional\nfixture_other", b"\nvc4\n", VC4_MEMBER),
    (b"# Local module requests\nfixture_other\nvc4 fixture_option=keep\n", b"",
     VC4_MEMBER.removeprefix("usr/") + ".xz"),
], ids=["missing-entry", "existing-entry"])
def test_boot_theme_stages_early_display_configuration(
    box, tmp_path, modules, append, module_member,
):
    boot = BootThemeBox(box, tmp_path, cmdline=STOCK_CMDLINE + " quiet")
    boot.set_boundary(vc4_member=module_member)
    (boot.initramfs_conf / "modules").write_bytes(modules)

    def original_config():
        return {
            str(path.relative_to(boot.initramfs_conf)): (
                path.read_bytes() if path.is_file() else None, stat.S_IMODE(path.stat().st_mode),
            )
            for path in boot.initramfs_conf.rglob("*")
        }

    before = original_config()
    result = boot.run(BOOT_FLAG)
    assert result.returncode == 0, f"boot-theme apply should succeed: {result.stderr}"
    boot.assert_safe_calls()
    events = boot.events()
    [build] = [e for e in events if e[0] == "mkinitramfs"]
    observations = [e for e in events if e[0] == "alternate-config"]
    assert len(observations) == 1, (
        f"expected one mkinitramfs -d observation, got {len(observations)}"
    )
    _assert_alternate_build(boot, events, build, observations[0])

    inputs = observations[0][2]
    staged_modules = bytes.fromhex(inputs["modules"]["bytes"])
    assert staged_modules == modules + append
    assert sum(line.split()[:1] == [b"vc4"] for line in staged_modules.splitlines()) == 1
    marker = EARLY_VC4_MARKER.removeprefix("conf/")
    assert bytes.fromhex(inputs[marker]["bytes"]) == EARLY_VC4_MARKER_BYTES
    for name in ("initramfs.conf", "conf.d/local-panel", PANEL_HOOK):
        assert bytes.fromhex(inputs[name]["bytes"]) == before[name][0]
    assert inputs[PANEL_HOOK]["executable"]
    assert original_config() == before

    required = {*BOOT_MEMBERS, EARLY_VC4_MARKER, LOAD_LIST_MEMBER, module_member}
    for phase in ("staged", "published"):
        assert required <= _archive_members(events, phase)
    _assert_boot_apply(boot, result, (STOCK_CMDLINE + f" quiet splash {CURSOR_TOKEN}\n").encode())
    assert not list(boot.scratch.iterdir()), "staging left files in scratch"


@pytest.mark.parametrize("fault,refusal", [
    ("live-edid-missing", CURRENT_REFUSAL),
    ("live-unreadable", CURRENT_REFUSAL),
    ("cmdline-missing-video", CMDLINE_REFUSAL),
    ("cmdline-missing-edid", CMDLINE_REFUSAL),
    ("backup-disk-full", STAGED_REFUSAL),
    ("mkinitramfs-error", STAGED_REFUSAL),
    ("staged-disk-full", STAGED_REFUSAL),
    ("staged-edid-missing", STAGED_REFUSAL),
    ("staged-script-missing", STAGED_REFUSAL),
    ("staged-splash-missing", STAGED_REFUSAL),
    ("staged-edid-decoy", STAGED_REFUSAL),
    ("interrupted-before-swap", STAGED_REFUSAL),
    ("swapped-unreadable", SWAP_REFUSAL),
    ("rollback-incomplete", ROLLBACK_REFUSAL),
], ids=[
    "live-edid-missing", "live-unreadable", "cmdline-missing-video", "cmdline-missing-edid",
    "backup-disk-full", "mkinitramfs-error", "staged-disk-full", "staged-edid-missing",
    "staged-script-missing", "staged-splash-missing", "staged-edid-decoy",
    "interrupted-before-swap", "swapped-unreadable", "rollback-incomplete",
])
def test_boot_theme_refuses_without_leaving_unverified_boot_state(box, tmp_path, fault, refusal):
    original = STOCK_CMDLINE
    if fault == "cmdline-missing-video":
        original = original.replace(" " + PANEL_VIDEO, "")
    if fault == "cmdline-missing-edid":
        original = original.replace(" " + PANEL_EDID, "")
    boot = BootThemeBox(
        box, tmp_path, fault=fault, cmdline=original, selection=fault != "staged-script-missing",
    )
    # An already configured desktop should see neither a new config nor a changed wallpaper.
    boot.wallpaper.parent.mkdir(parents=True)
    wallpaper_before = b"previous system wallpaper\n"
    boot.wallpaper.write_bytes(wallpaper_before)
    desk = box.home / ".config/pcmanfm/LXDE-pi"
    result = boot.run(BOOT_FLAG)
    assert result.returncode != 0, f"{fault} must refuse the boot-theme apply"
    messages = [line.strip().removeprefix("provision: ")
                for line in (result.stdout + "\n" + result.stderr).splitlines()]
    assert refusal in messages, f"missing refusal for {fault}: {result.stderr}"
    boot.assert_safe_calls()
    assert not any(line.startswith(("  did    ", "  ok     "))
                   for line in _boot_theme_output(result))
    assert "reboot to bring" not in result.stdout
    assert boot.cmdline.read_bytes() == boot.cmdline_before
    if boot.selection_before is None:
        assert not boot.selection.exists(), "rollback must restore a previously absent selection"
    else:
        assert boot.selection.read_bytes() == boot.selection_before
    assert boot.wallpaper.read_bytes() == wallpaper_before and not desk.exists()

    events = boot.events()
    live_list = ("lsinitramfs", str(boot.live))
    theme = ("plymouth-set-default-theme", "sigint")
    builds = [e for e in events if e[0] == "mkinitramfs"]
    moves = _boot_moves(events, boot.live)
    late = fault in ("swapped-unreadable", "rollback-incomplete")
    if fault.startswith("cmdline-"):
        assert theme not in events and not builds
    else:
        assert live_list in events
        if fault in ("live-edid-missing", "live-unreadable", "backup-disk-full"):
            assert theme not in events and not builds
        else:
            [build] = builds
            assert events.index(live_list) < events.index(theme) < events.index(build)
            if fault not in ("mkinitramfs-error", "staged-disk-full"):
                assert ("lsinitramfs", build[2]) in events[events.index(build) + 1:]
    if late:
        assert moves, "post-swap failure fixture never reached the swap"
        assert live_list in events[events.index(moves[0]) + 1:]
        assert ("fault", "swapped-unreadable") in events
    else:
        assert not moves, "an unverified archive was published"
        assert not _boot_moves(events, boot.cmdline)
    if fault in ("live-unreadable", "backup-disk-full", "mkinitramfs-error", "staged-disk-full",
                 "interrupted-before-swap"):
        assert ("fault", fault) in events, "the injected failure was never reached"
    if fault == "rollback-incomplete":
        # Persistent boot I/O failure blocks restoring that one file. Retain the recovery copy
        # and never claim the previous live image is back.
        assert ("fault", "restore-blocked") in events
        backups = [Path(e[2]) for e in events
                   if e[:2] == ("backup-before-selection", str(boot.live))]
        assert any(p.is_file() and p.read_bytes() == CURRENT_ARCHIVE.encode() for p in backups)
        assert SWAP_REFUSAL not in messages
    else:
        assert boot.live.read_bytes() == CURRENT_ARCHIVE.encode()
    assert boot.config.read_bytes() == boot.config_before

    boot.clear_calls()
    before_preview = boot.snapshot()
    _assert_preview(boot, boot.run("--check", BOOT_FLAG), before_preview)


@pytest.mark.parametrize("phase,member,decoy", [
    ("staged", EARLY_VC4_MARKER, ""),
    ("staged", LOAD_LIST_MEMBER, ""),
    ("staged", VC4_MEMBER, VC4_MEMBER.replace("/vc4.ko", "/not-vc4.ko")),
    ("published", EARLY_VC4_MARKER, ""),
    # This release matches a regex built from KERNEL_RELEASE without escaping its . and +.
    ("published", VC4_MEMBER, VC4_MEMBER.replace(KERNEL_RELEASE, "6x12y1199rpt-rpi-v8")),
], ids=[
    "stage-missing-marker", "stage-missing-load-list", "stage-lookalike-vc4",
    "post-missing-marker", "post-wrong-release-vc4",
])
def test_boot_theme_refuses_unverified_early_display_image(
    box, tmp_path, phase, member, decoy,
):
    boot = BootThemeBox(box, tmp_path)
    early_members = (LOAD_LIST_MEMBER, EARLY_VC4_MARKER, VC4_MEMBER)
    boot.set_boundary(early_defect={
        "phase": phase, "member": member, "decoy": decoy, "legacy_members": early_members,
    })
    originals = {path: path.read_bytes() for path in (boot.live, boot.cmdline, boot.selection)}
    boot.wallpaper.parent.mkdir(parents=True)
    wallpaper_before = b"previous system wallpaper\n"
    boot.wallpaper.write_bytes(wallpaper_before)

    result = boot.run(BOOT_FLAG)
    boot.assert_safe_calls()
    events = boot.events()
    [build] = [e for e in events if e[0] == "mkinitramfs"]
    [listing] = [e for e in events if e[:2] == ("archive-members", phase)]
    expected = {*BOOT_MEMBERS, *early_members} - {member}
    if decoy:
        expected.add(decoy)
    assert set(listing[2]) == expected, f"the {phase} listing must have only the intended defect"
    moves = _boot_moves(events, boot.live)
    assert events.index(build) < events.index(listing)
    if phase == "published":
        assert moves and events.index(moves[0]) < events.index(listing)
    assert result.returncode != 0, (
        f"{phase} archive defect in {member} must refuse boot-theme apply"
    )

    assert any("early vc4" in line for line in (result.stdout + result.stderr).splitlines())
    assert not any(line.startswith(("  did    ", "  ok     "))
                   for line in _boot_theme_output(result))
    if phase == "staged":
        assert not moves and not _boot_moves(events, boot.cmdline)
    else:
        assert len(moves) == 2 and events.index(listing) < events.index(moves[-1])
    assert boot.wallpaper.read_bytes() == wallpaper_before
    assert not (box.home / ".config/pcmanfm/LXDE-pi").exists()
    backup_root = boot.root / "var/backups/sigint101-boot-theme"
    [backup] = [path for path in backup_root.iterdir() if path.is_dir()]
    for path, body in originals.items():
        assert path.read_bytes() == body, f"{path.name} was not restored"
        assert (backup / path.name).read_bytes() == body
    assert not (backup_root / "pending-transaction").exists()
    assert boot.config.read_bytes() == boot.config_before

    boot.clear_calls()
    before_preview = boot.snapshot()
    _assert_preview(boot, boot.run("--check", BOOT_FLAG), before_preview)


def test_boot_theme_end_to_end_preview_apply_clean_preview_and_retry(box, tmp_path):
    boot = BootThemeBox(box, tmp_path)
    baseline = boot.run("--check")
    assert baseline.returncode == 0, baseline.stderr
    kiosk = _boot_kiosk_verdict(baseline)
    assert kiosk.startswith("  ok     ")
    boot.clear_calls()
    before = boot.snapshot()
    pending = boot.run("--check", BOOT_FLAG)
    _assert_preview(boot, pending, before)
    assert _boot_kiosk_verdict(pending) == kiosk

    boot.clear_calls()
    applied = boot.run(BOOT_FLAG)
    _assert_boot_apply(boot, applied, THEMED_CMDLINE)
    assert _boot_kiosk_verdict(applied) == kiosk
    desktop = box.home / ".config/pcmanfm/LXDE-pi/desktop-items-0.conf"
    desktop_keys = {
        f"wallpaper={boot.wallpaper}", "wallpaper_mode=crop", "wallpaper_common=1",
    }
    assert desktop.is_file() and desktop_keys <= set(desktop.read_text().splitlines())
    assert not (box.home / ".local/share/sigint101").exists()
    gtk = box.home / ".themes/SIGINT101/gtk-3.0/gtk.css"
    assert gtk.is_file() and ("root-owned", str(gtk)) not in boot.events()

    boot.clear_calls()
    before = boot.snapshot()
    clean = boot.run("--check", BOOT_FLAG)
    assert clean.returncode == 0, clean.stderr
    assert any(line.startswith("  ok     ") for line in _boot_theme_output(clean))
    assert not _boot_would_lines(clean)
    assert _boot_kiosk_verdict(clean) == kiosk
    assert boot.snapshot() == before
    assert not [e for e in boot.events() if e[0] in {"sudo", "mkinitramfs"}]
    boot.assert_safe_calls()

    boot.clear_calls()
    retry = boot.run(BOOT_FLAG)
    assert retry.returncode == 0, retry.stderr
    assert _boot_kiosk_verdict(retry) == kiosk
    assert not [e for e in boot.events() if e[0] in {"mkinitramfs", "plymouth-set-default-theme"}]
    assert boot.snapshot() == before, "retry changed an already applied installation"
    boot.assert_safe_calls()

    desktop_retry = boot.run(script=boot.desktop_script)
    assert desktop_retry.returncode == 0, desktop_retry.stderr
    assert desktop_keys <= set(desktop.read_text().splitlines())
    assert not (box.home / ".local/share/sigint101").exists()


def _seed_installed_theme(boot, members):
    boot.set_boundary(current_members=members)
    boot.selection.write_text("[Daemon]\nTheme=sigint\n")
    theme = boot.root / THEME_DIR
    theme.mkdir(parents=True)
    for name in THEME_FILES:
        shutil.copyfile(boot.script.parent / "desktop/plymouth/sigint" / name, theme / name)


BOOT_THEME_MATCH = (
    "  ok     Plymouth theme sigint, verified initramfs, "
    "kernel command line and firmware config match"
)


@pytest.fixture
def themed_boot(box, tmp_path):
    boot = BootThemeBox(box, tmp_path, cmdline=THEMED_CMDLINE.decode().removesuffix("\n"),
                        config=THEMED_BOOT_CONFIG, durability=True)
    _seed_installed_theme(boot, (*BOOT_MEMBERS, LOAD_LIST_MEMBER, EARLY_VC4_MARKER, VC4_MEMBER))
    return boot


@pytest.fixture
def older_boot_theme(themed_boot):
    script = themed_boot.root / THEME_DIR / "sigint.script"
    script.write_bytes(script.read_bytes() + b"\n# Previous theme revision\n")
    themed_boot.selection.write_text("[Daemon]\nTheme=sigint\n# Local configuration\n")
    return themed_boot


def _fail_boot_theme_upgrade(boot):
    boot.set_boundary(fault="mkinitramfs-error")
    result = boot.run(BOOT_FLAG)
    boot.assert_safe_calls()
    assert ("fault", "mkinitramfs-error") in boot.events()
    assert result.returncode != 0, result.stdout
    assert STAGED_REFUSAL in result.stderr
    assert BOOT_THEME_MATCH not in _boot_theme_output(result)


def test_boot_theme_failed_upgrade_preserves_previous_theme(older_boot_theme):
    boot = older_boot_theme
    originals = {path: path.read_bytes() for path in (boot.live, boot.cmdline, boot.config,
                                                     boot.selection)}
    script = boot.root / THEME_DIR / "sigint.script"
    previous_script = script.read_bytes()

    _fail_boot_theme_upgrade(boot)

    backup_root = boot.root / "var/backups/sigint101-boot-theme"
    [backup] = backup_root.iterdir()
    assert backup.is_dir() and re.fullmatch(r"\d{8}T\d{6}Z-\d+", backup.name)
    assert not (backup_root / "pending-transaction").exists()
    for path, body in originals.items():
        assert path.read_bytes() == body, f"{path.name} changed after the failed build"
        assert (backup / path.name).read_bytes() == body
    assert script.read_bytes() == previous_script, "packaged script left beside the old image"


def test_boot_theme_preview_after_failed_upgrade_still_offers_rebuild(older_boot_theme):
    boot = older_boot_theme
    _fail_boot_theme_upgrade(boot)
    boot.clear_calls()
    before = boot.snapshot()

    result = boot.run("--check", BOOT_FLAG)

    assert BOOT_THEME_MATCH not in _boot_theme_output(result), "preview accepted the old image"
    _assert_preview(boot, result, before)


def test_boot_theme_retry_rebuilds_even_if_upgrade_still_fails(older_boot_theme):
    boot = older_boot_theme
    _fail_boot_theme_upgrade(boot)
    boot.clear_calls()
    boot.set_boundary(fault="mkinitramfs-error")

    result = boot.run(BOOT_FLAG)

    boot.assert_safe_calls()
    assert any(e[0] == "mkinitramfs" for e in boot.events()), "retry skipped the rebuild"
    assert result.returncode != 0, result.stdout
    assert STAGED_REFUSAL in result.stderr
    assert BOOT_THEME_MATCH not in _boot_theme_output(result)
    assert boot.live.read_bytes() == CURRENT_ARCHIVE.encode()


def test_boot_theme_retry_after_failed_upgrade_verifies_a_rebuilt_image(older_boot_theme):
    boot = older_boot_theme
    _fail_boot_theme_upgrade(boot)
    boot.clear_calls()
    boot.set_boundary(fault="")

    result = boot.run(BOOT_FLAG)

    boot.assert_safe_calls()
    assert result.returncode == 0, result.stderr
    assert boot.live.read_bytes() == STAGED_ARCHIVE.encode(), "apply succeeded with the old image"
    events = boot.events()
    [build] = [e for e in events if e[0] == "mkinitramfs"]
    [publish] = _boot_moves(events, boot.live)
    stage_list = ("lsinitramfs", build[2])
    live_list = ("lsinitramfs", str(boot.live))
    assert events.index(build) < events.index(stage_list) < events.index(publish)
    assert live_list in events[events.index(publish) + 1:]
    assert "  did    set the default Plymouth theme, stage and verify the initramfs" in (
        _boot_theme_output(result)
    )
    assert boot.cmdline.read_bytes() == THEMED_CMDLINE
    assert boot.config.read_bytes() == THEMED_BOOT_CONFIG

    before = boot.snapshot()
    for args in (("--check", BOOT_FLAG), (BOOT_FLAG,)):
        boot.clear_calls()
        clean = boot.run(*args)
        assert clean.returncode == 0, clean.stderr
        assert BOOT_THEME_MATCH in _boot_theme_output(clean)
        assert not _boot_would_lines(clean)
        assert boot.snapshot() == before
        boot.assert_safe_calls()
        assert not [e for e in boot.events()
                    if e[0] in {"mkinitramfs", "plymouth-set-default-theme"}]


def test_boot_theme_matching_installation_does_not_rebuild(themed_boot):
    boot = themed_boot
    before = boot.snapshot()
    preview = boot.run("--check", BOOT_FLAG)
    assert preview.returncode == 0, preview.stderr
    assert BOOT_THEME_MATCH in _boot_theme_output(preview)
    assert boot.snapshot() == before
    assert not [e for e in boot.events() if e[0] in {"sudo", "mkinitramfs"}]
    boot.assert_safe_calls()

    boot.clear_calls()
    applied = boot.run(BOOT_FLAG)
    assert applied.returncode == 0, applied.stderr
    assert BOOT_THEME_MATCH in _boot_theme_output(applied)
    assert not [e for e in boot.events() if e[0] in {"mkinitramfs", "plymouth-set-default-theme"}]
    assert boot.live.read_bytes() == CURRENT_ARCHIVE.encode()
    boot.assert_safe_calls()


def test_boot_theme_preview_after_upgrade_rollback_still_offers_rebuild(older_boot_theme):
    boot = older_boot_theme
    boot.set_boundary(barrier_error=boot.live.name)
    rolled_back = boot.run(BOOT_FLAG)
    assert rolled_back.returncode != 0, rolled_back.stdout
    assert "boot-filesystem sync failed after updating initramfs8" in rolled_back.stderr
    assert len(_boot_moves(boot.events(), boot.live)) == 2
    assert boot.live.read_bytes() == CURRENT_ARCHIVE.encode()
    boot.assert_safe_calls()

    boot.clear_calls()
    before = boot.snapshot()
    result = boot.run("--check", BOOT_FLAG)
    assert BOOT_THEME_MATCH not in _boot_theme_output(result), "preview accepted the restored image"
    _assert_preview(boot, result, before)


def test_boot_theme_preview_detects_missing_firmware_splash_setting(box, tmp_path):
    boot = BootThemeBox(box, tmp_path, cmdline=THEMED_CMDLINE.decode().removesuffix("\n"))
    _seed_installed_theme(boot, (*BOOT_MEMBERS, LOAD_LIST_MEMBER, EARLY_VC4_MARKER, VC4_MEMBER))
    before = boot.snapshot()
    result = boot.run("--check", BOOT_FLAG)
    boot.assert_safe_calls()
    assert result.returncode == 0, result.stderr
    assert boot.snapshot() == before
    assert BOOT_CONFIG_WOULD in _boot_would_lines(result)
    assert not any(line.startswith("  ok     ") for line in _boot_theme_output(result))


def test_boot_theme_rechecks_legacy_image_with_only_vc4_payload(box, tmp_path):
    boot = BootThemeBox(box, tmp_path, cmdline=THEMED_CMDLINE.decode().removesuffix("\n"),
                        config=THEMED_BOOT_CONFIG)
    legacy_members = (*BOOT_MEMBERS, LOAD_LIST_MEMBER, VC4_MEMBER)
    _seed_installed_theme(boot, legacy_members)

    before = boot.snapshot()
    initial_cmdline = boot.cmdline.stat()
    preview = boot.run("--check", BOOT_FLAG)
    assert preview.returncode == 0, preview.stderr
    assert boot.snapshot() == before, "flagged preview changed the legacy boot set"
    boot.assert_safe_calls()
    assert _archive_members(boot.events(), "current") == set(legacy_members)
    assert not [e for e in boot.events() if e[0] in {
        "sudo", "mkinitramfs", "plymouth-set-default-theme", "sync",
    }]

    boot.clear_calls()
    applied = boot.run(BOOT_FLAG)
    assert applied.returncode == 0, applied.stderr
    boot.assert_safe_calls()
    events = boot.events()
    builds = [e for e in events if e[0] == "mkinitramfs"]
    assert len(builds) == 1, f"expected one staged rebuild for the legacy image, got {len(builds)}"
    [observation] = [e for e in events if e[0] == "alternate-config"]
    _assert_alternate_build(boot, events, builds[0], observation)
    assert BOOT_WOULD[2] in _boot_would_lines(preview)
    required = {*legacy_members, EARLY_VC4_MARKER}
    assert required <= _archive_members(events, "published")
    assert boot.cmdline.read_bytes() == THEMED_CMDLINE
    assert not _boot_moves(events, boot.cmdline)
    assert boot.cmdline.stat().st_ino == initial_cmdline.st_ino
    assert boot.cmdline.stat().st_mtime_ns == initial_cmdline.st_mtime_ns

    stable = boot.snapshot()
    for args in (("--check", BOOT_FLAG), (BOOT_FLAG,)):
        boot.clear_calls()
        result = boot.run(*args)
        assert result.returncode == 0, result.stderr
        assert any(line.startswith("  ok     ") for line in _boot_theme_output(result))
        assert not _boot_would_lines(result)
        assert boot.snapshot() == stable, f"{args} changed an already applied installation"
        boot.assert_safe_calls()
        events = boot.events()
        assert required <= _archive_members(events, "published")
        assert not [e for e in events if e[0] in {"mkinitramfs", "plymouth-set-default-theme"}]
        assert not _boot_moves(events, boot.live) and not _boot_moves(events, boot.cmdline)
        if "--check" in args:
            assert not [e for e in events if e[0] == "sudo"]

    boot.cmdline.write_bytes(THEMED_CMDLINE.replace(f" {CURSOR_TOKEN}".encode(), b""))
    incomplete = boot.run("--check", BOOT_FLAG)
    assert incomplete.returncode == 0, incomplete.stderr
    assert BOOT_CURSOR_WOULD in _boot_would_lines(incomplete)


@pytest.mark.parametrize("phase", ["current", "staged", "published"])
def test_boot_theme_accepts_long_exact_edid_listing(box, tmp_path, phase):
    boot = BootThemeBox(box, tmp_path, long_listing=phase)
    applied = boot.run(BOOT_FLAG)
    boot.assert_safe_calls()
    events = boot.events()
    completed = ("archive-list-complete", phase)
    assert completed in events, f"did not finish emitting the long {phase} archive listing"
    assert [e[1] for e in events if e[0] == "archive-list" and e[2] == "long"] == [phase]
    if phase in ("staged", "published"):
        [build] = [e for e in events if e[0] == "mkinitramfs"]
        assert events.index(build) < events.index(("archive-list", "staged",
                                                   "long" if phase == "staged" else "short"))
    if phase == "published":
        [publish, *_] = _boot_moves(events, boot.live)
        assert events.index(publish) < events.index(completed), "post-rename listing not reached"

    assert applied.returncode == 0, (
        f"valid long {phase} archive listing must not refuse or roll back apply: {applied.stderr}"
    )
    assert boot.cmdline.read_bytes() == THEMED_CMDLINE
    _assert_boot_apply(boot, applied, THEMED_CMDLINE)
    if phase == "published":
        before = boot.snapshot()
        for args in (("--check", BOOT_FLAG), (BOOT_FLAG,)):
            boot.clear_calls()
            result = boot.run(*args)
            boot.assert_safe_calls()
            events = boot.events()
            assert completed in events, f"{args} did not read the long themed archive"
            assert result.returncode == 0, result.stderr
            assert not _boot_would_lines(result), f"{args} proposed changes to the boot set"
            assert any(line.startswith("  ok     ") for line in _boot_theme_output(result))
            assert not [e for e in events if e[0] in {"mkinitramfs", "plymouth-set-default-theme"}]
            assert not [e for e in events if e[0] in {"cp", "mv", "rm", "install", "sync", "tee"}
                        and any(str(boot.live.parent) in arg for arg in e[1:])]
            assert boot.snapshot() == before, f"{args} changed an already applied installation"


def _boot_originals(boot):
    return {
        path: (path.read_bytes(), [path.stat().st_dev, path.stat().st_ino])
        for path in (boot.live, boot.cmdline, boot.config, boot.selection)
    }


def _durable_old_copies(recovery, originals):
    return {
        path: {Path(name) for name, (is_dir, data, identity) in recovery.items()
               if not is_dir and data == body.hex() and identity != original_inode}
        for path, (body, original_inode) in originals.items()
    }


def _assert_retained_copies(copies, originals):
    for path, backups in copies.items():
        body, _ = originals[path]
        assert any(p.is_file() and p.read_bytes() == body for p in backups), (
            f"no retained, independently durable pre-swap copy of {path.name}"
        )


def _assert_checked_boot_renames(events):
    renames = [i for i, e in enumerate(events) if e[0] == "firmware-rename"]
    problems = []
    for start, end in zip(renames, [*renames[1:], len(events)]):
        _, target, swap = events[start]
        name = Path(target).name
        if not swap["pinned"]:
            problems.append(f"{name} old inode was not pinned at mv")
        if not swap["sibling_synced"]:
            problems.append(f"{name} sibling was not synced before mv")
        following = events[start + 1:end]
        if any(e[:2] == ("power-cut", target) for e in following):
            continue
        barriers = [e for e in following if e[0] in {"boot-barrier", "boot-barrier-error"}
                    and e[1] == target]
        if not barriers:
            problems.append(f"{name} had no checked boot-filesystem sync after mv")
        elif not barriers[0][2]:
            problems.append(f"{name} old inode was not still pinned at boot-filesystem sync")
    assert not problems, "; ".join(problems)


@pytest.mark.parametrize("target", ["initramfs8", "cmdline.txt", "config.txt"])
def test_boot_theme_rolls_back_failed_post_rename_barrier(box, tmp_path, target):
    boot = BootThemeBox(box, tmp_path, durability=True)
    originals = _boot_originals(boot)
    boot.set_boundary(barrier_error=target)
    result = boot.run(BOOT_FLAG)
    boot.assert_safe_calls()
    events = boot.events()
    renames = [e for e in events if e[0] == "firmware-rename"]
    replacement = BOOT_REPLACEMENTS[target]
    assert any(Path(path).name == target and swap["replacement"] == replacement.hex()
               for _, path, swap in renames), f"did not publish the verified {target} replacement"
    assert result.returncode != 0, (
        f"apply falsely reported success after renaming {target}: "
        "a failing post-rename boot-filesystem sync must prevent success"
    )
    errors = [e for e in events if e[0] == "boot-barrier-error"]
    assert len(errors) == 1 and Path(errors[0][1]).name == target
    assert re.search(r"sync|barrier|durab", result.stdout + result.stderr, re.IGNORECASE), (
        f"result did not identify the boot-filesystem sync failure: {result.stderr}"
    )
    assert not boot.wallpaper.exists()
    assert not any(line.startswith(("  did    ", "  ok     "))
                   for line in _boot_theme_output(result))
    for path, (body, _) in originals.items():
        assert path.read_bytes() == body, f"{path.name} was not restored on sync failure"
    _assert_retained_copies(_durable_old_copies(renames[0][2]["recovery"], originals), originals)
    _assert_checked_boot_renames(events)


def _read_boot_bytes(path):
    try:
        return path.read_bytes()
    except OSError:
        return None


def _assert_bootable_set(boot, listing, reason):
    image, cmdline = (_read_boot_bytes(p) for p in (boot.live, boot.cmdline))
    unreadable = [p.name for p, body in ((boot.live, image), (boot.cmdline, cmdline))
                  if body is None]
    assert not unreadable, f"{reason}: {', '.join(unreadable)} unreadable"
    assert image in (CURRENT_ARCHIVE.encode(), STAGED_ARCHIVE.encode()), reason
    assert cmdline in (boot.cmdline_before, THEMED_CMDLINE), reason
    lines = cmdline.decode().splitlines()
    assert len(lines) == 1 and {PANEL_VIDEO, PANEL_EDID} <= set(lines[0].split()), reason
    panel_path = next(t.split(":", 1)[1] for t in lines[0].split() if t == PANEL_EDID)
    members = set(listing.stdout.splitlines())
    assert listing.returncode == 0 and f"usr/lib/firmware/{panel_path}" in members, (
        f"{reason}: initramfs8 does not list the exact EDID named by cmdline.txt"
    )
    if "splash" in lines[0].split():
        assert image == STAGED_ARCHIVE.encode(), f"{reason}: old initramfs8 with new cmdline.txt"
    if image == STAGED_ARCHIVE.encode():
        assert {f"{THEME_DIR}/sigint.script", f"{THEME_DIR}/splash.png"} <= members, (
            f"{reason}: the themed initramfs8 is incomplete"
        )


def _restored_from(events, copies, destination, body):
    reached = {str(path) for path in copies}
    for event in events:
        if event[0] == "recovery-copy":
            _, src, dst, data = event
            if src in reached and data == body.hex():
                reached.add(dst)
        if event[:2] == ("firmware-rename", str(destination)):
            swap = event[2]
            if swap["source"] in reached and swap["replacement"] == body.hex():
                reached.add(str(destination))
    return str(destination) in reached


def _assert_pending_recovery(boot, retry, events, originals, copies, before_retry):
    # Validation of the live image must see a restored baseline, not a readable but
    # interrupted publication. Restoring selection also makes an all-old boot pair observable.
    validation = next((i for i, e in enumerate(events)
                       if e == ("lsinitramfs", str(boot.live))), len(events))
    for path, (body, _) in originals.items():
        if before_retry[path] != body:
            assert _restored_from(events[:validation], copies[path], path, body), (
                f"fresh flagged retry did not restore {path.name} from the durable pending "
                f"transaction before normal validation: {retry.stderr.strip()}"
            )
    assert retry.returncode == 0, f"fresh flagged retry did not finish recovery: {retry.stderr}"
    assert boot.live.read_bytes() == STAGED_ARCHIVE.encode()
    assert boot.cmdline.read_bytes() == THEMED_CMDLINE
    assert boot.config.read_bytes() == THEMED_BOOT_CONFIG
    assert boot.selection.read_text() == "[Daemon]\nTheme=sigint\n"
    _assert_bootable_set(boot, boot.archive_listing(), "after fresh flagged retry")
    _assert_retained_copies(copies, originals)
    _assert_checked_boot_renames(events)


@pytest.mark.parametrize("target", ["initramfs8", "cmdline.txt", "config.txt"])
@pytest.mark.parametrize("lands", [False, True], ids=["rename-reverted", "rename-landed"])
def test_boot_theme_recovers_cut_after_firmware_rename(box, tmp_path, target, lands):
    boot = BootThemeBox(box, tmp_path, durability=True)
    originals = _boot_originals(boot)
    boot.set_boundary(cut_after=target, rename_lands=lands)
    interrupted = boot.run(BOOT_FLAG)
    boot.assert_safe_calls()
    events = boot.events()
    renames = [e for e in events if e[0] == "firmware-rename"]
    canonical = boot.live.with_name(target)
    replacement = BOOT_REPLACEMENTS[target]
    assert renames and renames[-1][1] == str(canonical), f"no completed rename of {target}"
    assert renames[-1][2]["replacement"] == replacement.hex(), (
        f"cut did not reach a real rename of the verified {target} replacement"
    )
    assert ("archive-list", "staged", "short") in events[:events.index(renames[0])]
    [cut] = [e for e in events if e[0] == "power-cut"]
    assert cut[1] == str(canonical) and interrupted.returncode == -signal.SIGKILL
    assert not any(e[:2] == ("boot-barrier", str(canonical)) for e in events), (
        "cut must precede a successful boot-filesystem sync of the target"
    )
    boot.materialize_cut(*cut[2:])
    before_retry = {path: _read_boot_bytes(path) for path in originals}
    copies = _durable_old_copies(renames[0][2]["recovery"], originals)

    # Still observe the fresh process on red, after asserting the pre-rerun disk. A broken
    # live set must not hide that the pending transaction is also unrecoverable on retry.
    failures = []

    def check(assertion, *args):
        try:
            assertion(*args)
        except AssertionError as exc:
            failures.append(str(exc))

    def assert_cut_bootable():
        _assert_bootable_set(
            boot, boot.archive_listing(), "pre-rerun boot set must be unattended-bootable",
        )
        assert before_retry[canonical] == (replacement if lands else originals[canonical][0])
        assert before_retry[boot.config] in (boot.config_before, THEMED_BOOT_CONFIG)
        if canonical == boot.cmdline:
            assert before_retry[boot.live] == STAGED_ARCHIVE.encode()

    check(assert_cut_bootable)
    check(_assert_checked_boot_renames, events)
    check(_assert_retained_copies, copies, originals)

    boot.set_boundary(cut_after="")
    boot.clear_calls()
    retry = boot.run(BOOT_FLAG)
    boot.assert_safe_calls()
    check(_assert_pending_recovery, boot, retry, boot.events(), originals, copies, before_retry)
    assert not failures, "\n".join(failures)


def test_boot_theme_recovers_older_pending_record_without_firmware_config(box, tmp_path):
    boot = BootThemeBox(box, tmp_path, config=THEMED_BOOT_CONFIG, durability=True)
    backup_root = boot.root / "var/backups/sigint101-boot-theme"
    backup = backup_root / "older-transaction"
    backup.mkdir(parents=True)
    pending = backup_root / "pending-transaction"
    pending.write_text(f"backup={backup.name}\nselection_existed=1\n")
    originals = _boot_originals(boot)
    old_paths = (boot.live, boot.cmdline, boot.selection)
    for path in old_paths:
        (backup / path.name).write_bytes(originals[path][0])
    boot.live.write_bytes(STAGED_ARCHIVE.encode())
    boot.cmdline.write_text(STOCK_CMDLINE + " splash quiet\n")
    boot.selection.write_text("[Daemon]\nTheme=sigint\n")

    result = boot.run(BOOT_FLAG)
    boot.assert_safe_calls()
    assert result.returncode == 0, result.stdout + result.stderr
    events = boot.events()
    validation = events.index(("lsinitramfs", str(boot.live)))
    for path in old_paths:
        assert _restored_from(
            events[:validation], {backup / path.name}, path, originals[path][0],
        ), f"the older pending record did not restore {path.name} before validation"
    assert not pending.exists()
    assert boot.config.read_bytes() == boot.config_before
    assert not _boot_moves(events, boot.config)
    assert boot.cmdline.read_bytes() == THEMED_CMDLINE
