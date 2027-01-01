#!/bin/sh
# ABOUTME: Remove the updater and restore course startup.
# ABOUTME: Leave the selected version and saved progress in place.
set -eu
if [ -f "$HOME/.config/systemd/user/device-updates.timer" ]; then
    systemctl --user disable --now device-updates.timer
fi
python3 -I - "$(dirname "$0")" <<'PY'
import subprocess, sys, tempfile
from pathlib import Path

src = Path(sys.argv[1]).resolve()
template = src / "sigint101-autostart.desktop"
if template.exists():
    sys.path.insert(0, str(src))
else:
    sys.path.insert(0, str(src.parent))
    template = src.parent / "deploy/kiosk/sigint101-autostart.desktop"
from device_updates.store import Store, write

home = Path.home()
s = Store()
with s.lock() as held:
    if not held:
        sys.exit("Update in progress")
    desktop = home / ".config/autostart/sigint101.desktop"
    shipped = template.read_text()
    if not desktop.exists() or desktop.read_bytes() != shipped.encode():
        write(desktop, shipped)
    (home / ".local/share/applications/device-updates.desktop").unlink(missing_ok=True)
    for name in ("device-updates.timer", "device-updates.service"):
        (home / ".config/systemd/user" / name).unlink(missing_ok=True)
    app = home / ".local/lib/device-updates"
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
    print("Course version:", s.current() or "first folder")
    # Keep the installed command intact until removal is complete.
    if app.exists():
        with tempfile.TemporaryDirectory(dir=app.parent) as tmp:
            app.rename(Path(tmp) / app.name)
PY
