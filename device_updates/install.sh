#!/bin/sh
# ABOUTME: Install the updater and its signing keys for this user.
# ABOUTME: Connect desktop startup and enable the hourly timer.
set -eu
if [ "$#" != 3 ] || [ "$3" != course ]; then
    echo "Usage: $0 RELEASE.pub RECOVERY.pub course" >&2
    exit 1
fi
python3 -I - "$(dirname "$0")" "$@" <<'PY'
import json, sys
from pathlib import Path

src = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(src.parent))
from device_updates.store import Store, write
from device_updates.signed import REPOSITORY, key_order, release_key

home = Path.home()
desktop = home / ".config/autostart/sigint101.desktop"
original = (src.parent / "deploy/kiosk/sigint101-autostart.desktop").read_text()
command = "/usr/local/bin/sigint101-course watch"
wrapper = r'/bin/sh -c "\\"\\$HOME/.local/lib/device-updates/at-start\\"; exec ' + command + '"'
installed = original.replace("Exec=" + command, "Exec=" + wrapper)
if desktop.is_symlink() or desktop.read_bytes() not in (original.encode(), installed.encode()):
    sys.exit("Unexpected course autostart entry")
keys = {}
for role, arg in zip(("release", "recovery"), sys.argv[2:4]):
    public = " ".join(Path(arg).read_text().split()[:2])
    line = release_key(public)
    keys[role] = line if role == "release" else f'recovery namespaces="git" {public}\n'

def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.read_bytes() != text.encode():
        write(path, text)

s = Store()
app = home / ".local/lib/device-updates"
with s.lock() as held:
    if not held:
        sys.exit("Update in progress")
    for role, line in keys.items():
        if not (role == "release" and (s.keys / role).exists() and key_order(s.keys)):
            put(s.keys / role, line)
    config = dict(thing=sys.argv[4], repository=REPOSITORY,
                  first_folder=str(home / "sigint-101"), service="sigint101.service",
                  address="http://127.0.0.1:8008", answer_seconds=60)
    put(s.root / "config.json", json.dumps(config))
    for path in src.glob("*.py"):
        put(app / "device_updates" / path.name, path.read_text())
    put(app / "sigint101-autostart.desktop", original)
    for name in ("run", "at-start", "remove.sh"):
        put(app / name, (src / name).read_text())
    (app / "at-start").chmod(0o700)
    (app / "remove.sh").chmod(0o700)
    for name in ("device-updates.timer", "device-updates.service"):
        put(home / ".config/systemd/user" / name, (src / name).read_text())
    put(home / ".local/share/applications/device-updates.desktop",
        '[Desktop Entry]\nType=Application\nName=Updates\n'
        'Icon=/usr/local/share/icons/hicolor/scalable/apps/sigint101.svg\nCategories=Education;\n'
        r'Exec=/bin/sh -c "exec \\"\\$HOME\\"/.local/lib/device-updates/at-start open"' + '\n')
    put(desktop, installed)
PY
systemctl --user daemon-reload
systemctl --user enable --now device-updates.timer
