# ABOUTME: Install and remove in a disposable desktop, parsing Exec with GLib.
# ABOUTME: Check manager reload semantics with a throwaway user service where available.
import json
import os
import subprocess
import uuid
from pathlib import Path

import pytest

from device_updates import page, switch
from device_updates.store import Store
from tests.test_device_updates_signed import keys

SHIPPED = Path("deploy/kiosk/sigint101-autostart.desktop").read_bytes()
COURSE_ENTRY = Path("deploy/kiosk/sigint101.desktop").read_text()
INSTALL = Path("device_updates/install.sh")
REMOVE = Path("device_updates/remove.sh")


def desktop_args(path):
    return json.loads(
        subprocess.check_output(
            [
                "/usr/bin/python3",
                "-c",
                """
import json, sys
from gi.repository import GLib
entry = GLib.KeyFile()
entry.load_from_file(sys.argv[1], GLib.KeyFileFlags.NONE)
print(json.dumps(GLib.shell_parse_argv(entry.get_string('Desktop Entry', 'Exec'))[1]))
""",
                path,
            ]
        )
    )


def entry_lines(text, *names):
    return [line for line in text.splitlines() if line.startswith(names)]


def test_menu_way():
    # The desktop menu shows the group first, and only then its entries.
    assert "Categories=Education;" in COURSE_ENTRY.splitlines()
    (words,) = page.result_screen(None, "updated").lines
    assert "then Menu, Education, Updates, Go back." in words
    guide = Path("docs/device-updates.md").read_text()
    assert guide.count("Menu →") == guide.count("Menu → Education → Updates →") == 2


@pytest.mark.parametrize("busy", [True, False])
def test_install_remove(tmp_path, monkeypatch, busy):
    home = tmp_path / "user folder"
    desktop = home / ".config/autostart/sigint101.desktop"
    desktop.parent.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(home / "runtime"))
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin")
    ctl = tmp_path / "systemctl"
    ctl.write_text('#!/bin/sh\necho "$@" >>"$HOME/log"\n')
    ctl.chmod(0o755)
    keys(tmp_path)
    release = tmp_path / "release.key.pub"
    recovery = tmp_path / "recovery.key.pub"
    release.write_text(release.read_text().strip() + " comment\n")
    args = [INSTALL, release, recovery, "course"]
    desktop.write_bytes(SHIPPED + b"# locally changed\n")
    assert subprocess.run(args).returncode
    assert not (home / ".local").exists()
    desktop.write_bytes(SHIPPED)
    assert subprocess.run([INSTALL, tmp_path / "release.key", recovery, "course"]).returncode
    assert subprocess.run([*args[:-1], "other"]).returncode
    assert desktop.read_bytes() == SHIPPED
    state = home / ".local/state/device-updates"
    app = home / ".local/lib/device-updates"
    menu = home / ".local/share/applications/device-updates.desktop"
    units = home / ".config/systemd/user"
    timer = units / "device-updates.timer"
    service = units / "device-updates.service"
    for _ in range(2):
        subprocess.run(args, check=True)
        assert state.stat().st_mode & 0o777 == 0o700
        for role in ("release", "recovery"):
            assert (state / "keys" / role).read_bytes() == (tmp_path / role).read_bytes()
        config = json.loads((state / "config.json").read_text())
        assert config == dict(
            thing="course",
            first_folder=str(home / "sigint-101"),
            address="http://127.0.0.1:8008",
            answer_seconds=60,
            service="sigint101.service",
            repository="https://github.com/wittyreference/sigint-101.git",
        )
        assert "OnStartupSec=3min" in timer.read_text()
        assert "OnUnitActiveSec=1h" in timer.read_text()
        assert " -I %h/.local/lib/device-updates/run look" in service.read_text()
        assert "--user enable --now device-updates.timer" in (home / "log").read_text()
        assert "Name=Updates" in menu.read_text() and "at-start open" in desktop_args(menu)[-1]
        beside = entry_lines(COURSE_ENTRY, "Categories=", "Icon=")
        assert len(beside) == 2 and entry_lines(menu.read_text(), "Categories=", "Icon=") == beside
        assert desktop_args(desktop) == [
            "/bin/sh",
            "-c",
            '"$HOME/.local/lib/device-updates/at-start"; '
            "exec /usr/local/bin/sigint101-course watch",
        ]
        subprocess.run([app / "at-start"], cwd=home, check=True)
        assert "--user stop device-updates-page.service" in (home / "log").read_text()
    log = home / "log"
    log.write_text("")
    run = app / "run"
    if busy:
        original = run.read_text()
        run.write_text(
            original.replace(
                "main()",
                "from device_updates.store import Store\n"
                "from contextlib import nullcontext\n"
                "Store.lock = lambda self, timeout=10: print(timeout) or nullcontext(False)\n"
                "main()",
            )
        )
        unfinished = [
            state / "versions/2-0123456789ab.part/file",
            home / "runtime/systemd/user/sigint101.service.d/60-device-updates-trial.conf",
        ]
        for path in unfinished:
            path.parent.mkdir(parents=True)
            path.write_text("")

        def waits(*words):
            log.write_text("")
            seconds = subprocess.check_output([app / "at-start", *words], text=True).split()
            assert log.read_text() == "--user stop device-updates-page.service\n"
            assert all(path.exists() for path in unfinished)
            return seconds

        assert waits() == ["1", "1"]
        (home / "sigint-101/data").mkdir(parents=True)
        assert waits() == ["1", "1"]
        assert waits("open") == ["10", "10"]
        # After a start that was killed, a look may be repairing: cleanup waits for it.
        run.write_text(run.read_text() + "sys.exit('at-start' in sys.argv)\n")
        assert waits() == ["1", "10"]
        return
    run.write_text(
        run.read_text().replace(
            "main()",
            "from device_updates import page\n"
            "page.launch = lambda *args: print('ready', flush=True)\n"
            "page.Session.wait = lambda self: input()\n"
            "main()",
        )
    )
    with subprocess.Popen(
        desktop_args(menu), stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    ) as first:
        assert first.stdout.readline() == "ready\n"
        subprocess.run(desktop_args(menu), check=True, timeout=4)
        assert not log.read_text() and first.poll() is None
        first.communicate("\n", timeout=4)
        assert first.returncode == 0
    log.write_text("")
    (app / "run").write_text("raise SystemExit(1)")
    subprocess.run(desktop_args(menu), check=True)
    assert "--user stop device-updates-page.service" in log.read_text()
    rotated = (tmp_path / "other").read_text().replace("other ", "release ").strip() + " order-2\n"
    (state / "keys/release").write_text(rotated)
    subprocess.run(args, check=True)
    assert (state / "keys/release").read_text() == rotated
    switch = units / "sigint101.service.d/50-device-updates.conf"
    switch.parent.mkdir(exist_ok=True)
    version = "2-0123456789ab"
    body = (
        f"[Service]\nWorkingDirectory=%h/.local/state/device-updates/versions/{version}\n"
        "Environment=PYTHONPYCACHEPREFIX=%h/.cache/device-updates/pycache\n"
    )
    switch.write_text(body)
    remove = app / "remove.sh"
    assert os.access(remove, os.X_OK)
    ctl.write_text('#!/bin/sh\n[ "$2" != daemon-reload ]\n')
    assert subprocess.run([remove], cwd=home).returncode
    assert remove.exists() and not timer.exists()
    ctl.write_text("#!/bin/sh\nexit 0\n")
    for script in (remove, REMOVE.resolve()):
        assert version in subprocess.check_output([script], cwd=home, text=True)
        assert desktop.read_bytes() == SHIPPED and switch.read_text() == body
        assert not any(p.exists() for p in (service, timer, app, menu))
        assert (state / "config.json").exists()


def test_real_user_manager(tmp_path):
    if (
        not os.getenv("XDG_RUNTIME_DIR")
        or subprocess.run(["systemctl", "--user", "show"], stdout=subprocess.DEVNULL).returncode
    ):
        pytest.skip("No systemd user manager in this session")
    name = f"device-updates-test-{uuid.uuid4().hex}.service"
    s = Store(tmp_path)
    (s.root / "config.json").write_text(json.dumps({"service": name}))
    unit = Path(os.environ["XDG_RUNTIME_DIR"]) / "systemd/user" / name
    trial = unit.with_name(name + ".d") / "60-device-updates-trial.conf"
    trial.parent.mkdir(parents=True)
    try:
        unit.write_text(
            "[Service]\nType=oneshot\nRemainAfterExit=yes\nExecStart=/bin/pwd\nWorkingDirectory=/\n"
        )
        trial.write_text(f"[Service]\nWorkingDirectory={tmp_path}\n")
        for expected in (str(tmp_path).encode(), b"/"):
            switch.control(s, "daemon-reload")
            switch.control(s, "start")
            assert switch.control(s, "show", "-p", "WorkingDirectory", "--value") == expected
            switch.stop(s)
            trial.unlink(missing_ok=True)
    finally:
        subprocess.run(["systemctl", "--user", "stop", name])
        trial.unlink(missing_ok=True)
        trial.parent.rmdir()
        unit.unlink(missing_ok=True)
        switch.control(s, "daemon-reload")


def test_memory_limit():
    assert "MemoryMax=1G" in Path("device_updates/device-updates.service").read_text().splitlines()
