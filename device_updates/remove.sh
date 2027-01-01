#!/bin/sh
# ABOUTME: Remove the updater and restore course startup.
# ABOUTME: Leave the selected version and saved progress in place.
set -eu
if [ -f "$HOME/.config/systemd/user/device-updates.timer" ]; then
    systemctl --user disable --now device-updates.timer
fi
python3 -I - "$(dirname "$0")" <<'PY'
import shutil, sys
from pathlib import Path

root = Path(sys.argv[1]).resolve().parent
sys.path.insert(0, str(root))
from device_updates.store import Store, write

home = Path.home()
s = Store()
with s.lock() as held:
    if not held:
        sys.exit("Update in progress")
    desktop = home / ".config/autostart/sigint101.desktop"
    shipped = (root / "deploy/kiosk/sigint101-autostart.desktop").read_text()
    if not desktop.exists() or desktop.read_bytes() != shipped.encode():
        write(desktop, shipped)
    (home / ".local/share/applications/device-updates.desktop").unlink(missing_ok=True)
    for name in ("device-updates.timer", "device-updates.service"):
        (home / ".config/systemd/user" / name).unlink(missing_ok=True)
    app = home / ".local/lib/device-updates"
    if app.exists():
        shutil.rmtree(app)
    print("Course version:", s.current() or "first folder")
PY
systemctl --user daemon-reload
