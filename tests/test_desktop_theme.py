# ABOUTME: Tests for deploy/desktop/apply-theme.sh (the phosphor-terminal desktop) run as real bash.
# ABOUTME: gsettings, fc-cache, fc-list, pgrep and friends are stubs on PATH (the OS boundary).

import shutil
from pathlib import Path

import pytest

from tests.test_kiosk_deploy import INSTALL, Box

pytestmark = pytest.mark.slow

REPO = Path(__file__).resolve().parent.parent
THEME = REPO / "deploy" / "desktop" / "apply-theme.sh"


@pytest.fixture
def box(tmp_path):
    b = Box(tmp_path)
    yield b
    b.close()


def _path_without_fontconfig(box, tmp_path):
    """A PATH for this box with no fontconfig anywhere on it, whatever the host has installed.

    Deleting the fc-cache and fc-list stubs is not enough. The box searches /usr/bin after its
    stubs, so on a host with fontconfig installed the real tools answer in the stubs' place, and
    the run is not one without fontconfig. Instead every tool on the box's PATH is linked into one
    directory, leaving out fontconfig's own (all named fc-*), and that directory is the whole PATH.
    """
    tools = tmp_path / "no-fontconfig"
    tools.mkdir()
    for directory in box.env()["PATH"].split(":"):
        for tool in Path(directory).iterdir():
            link = tools / tool.name
            # The first directory to name a tool wins, as in a PATH lookup: stubs before the host.
            if not tool.name.startswith("fc-") and not link.is_symlink():
                link.symlink_to(tool)
    return str(tools)


def test_a_box_without_fontconfig_still_installs_the_theme(box, tmp_path):
    # A box with no fontconfig yet (a bare image provisioned over SSH) gets every file; the font
    # cache and the font choice wait for the desktop's own fontconfig.
    path = _path_without_fontconfig(box, tmp_path)
    for tool in ("fc-cache", "fc-list"):
        assert shutil.which(tool, path=path) is None, f"{tool} is still on the box's PATH"
    run = box.run(THEME, PATH=path)
    assert run.returncode == 0, run.stderr
    assert (box.home / ".themes/SIGINT101/gtk-3.0/gtk.css").is_file()
    assert "gsettings set org.gnome.desktop.interface font-name PT Mono 11" not in box.calls(
        "gsettings")


def _keys(path):
    return [ln for ln in path.read_text().splitlines() if "=" in ln]


def test_the_theme_installs_the_gtk_theme_frames_wallpaper_and_fonts(box):
    run = box.run(THEME)
    assert run.returncode == 0, run.stderr
    home = box.home
    assert (home / ".themes/SIGINT101/gtk-3.0/gtk.css").is_file()
    assert (home / ".themes/SIGINT101/index.theme").is_file()
    assert (home / ".config/labwc/themerc-override").is_file()
    assert (home / ".local/share/sigint101/wallpaper.png").is_file()
    assert list((home / ".local/share/fonts/sigint101").glob("ptmono-*.woff2"))
    assert list((home / ".local/share/fonts/sigint101").glob("russoone-*.woff2"))


def test_the_theme_selects_the_gtk_theme_and_the_mono_font(box):
    box.run(THEME)
    calls = box.calls("gsettings")
    assert "gsettings set org.gnome.desktop.interface gtk-theme SIGINT101" in calls
    assert "gsettings set org.gnome.desktop.interface font-name PT Mono 11" in calls


def test_every_pcmanfm_screen_file_gets_the_wallpaper_and_green_labels(box):
    # On the Wayland desktop pcmanfm keeps one file per screen; the old wallpaper is replaced.
    desk = box.home / ".config/pcmanfm/LXDE-pi"
    desk.mkdir(parents=True)
    screen = desk / "desktop-items-HDMI-A-1.conf"
    screen.write_text("[*]\nwallpaper=/usr/share/rpd-wallpaper/fisherman.jpg\nshow_trash=1\n")
    box.run(THEME)
    keys = _keys(screen)
    assert f"wallpaper={box.home}/.local/share/sigint101/wallpaper.png" in keys
    assert "desktop_bg=#000000000000" in keys
    assert "desktop_fg=#2e2ee6e66a6a" in keys
    assert "show_trash=1" in keys                      # the learner's other settings stay
    assert not (desk / "desktop-items-0.conf").exists()


def test_a_desktop_file_is_made_when_pcmanfm_has_none_yet(box):
    box.run(THEME)
    made = box.home / ".config/pcmanfm/LXDE-pi/desktop-items-0.conf"
    assert "desktop_bg=#000000000000" in _keys(made)


def test_applying_twice_sets_each_key_once(box):
    box.run(THEME)
    box.run(THEME)
    desk = _keys(box.home / ".config/pcmanfm/LXDE-pi/desktop-items-0.conf")
    term = _keys(box.home / ".config/lxterminal/lxterminal.conf")
    assert len(desk) == len({k.split("=")[0] for k in desk})
    assert len(term) == len({k.split("=")[0] for k in term})


def test_the_terminal_goes_phosphor_green_on_black_in_pt_mono(box):
    box.run(THEME)
    term = _keys(box.home / ".config/lxterminal/lxterminal.conf")
    assert "fgcolor=rgb(46,230,106)" in term
    assert "bgcolor=rgb(0,0,0)" in term
    assert "fontname=PT Mono 11" in term


def test_install_applies_the_desktop_theme(box):
    run = box.run(INSTALL)
    assert run.returncode == 0, run.stderr
    assert "desktop theme: SIGINT101 applied" in run.stdout
    assert (box.home / ".themes/SIGINT101/gtk-3.0/gtk.css").is_file()


_DESKTOP_APPEARANCE = {
    "wallpaper_mode": "crop",
    "wallpaper_common": "1",
    "desktop_bg": "#000000000000",
    "desktop_shadow": "#000000000000",
    "desktop_fg": "#2e2ee6e66a6a",
    "desktop_font": "PT Mono 11",
}


@pytest.mark.parametrize("existing_screens", [True, False], ids=["screens", "fallback"])
def test_system_wallpaper_is_selected_without_writing_course_progress(
    box, tmp_path, existing_screens,
):
    theme_dir = tmp_path / "system/usr/local/share/sigint101/theme"
    system_wallpaper = theme_dir / "wallpaper.png"
    progress = box.home / ".local/share/sigint101"
    stock_wallpaper = progress / "wallpaper.png"
    desk = box.home / ".config/pcmanfm/LXDE-pi"
    if existing_screens:
        desk.mkdir(parents=True)
        screens = [desk / f"desktop-items-{port}.conf" for port in ("HDMI-A-1", "HDMI-A-2")]
        for screen in screens:
            screen.write_text("[*]\nwallpaper=old.png\nwallpaper_mode=stretch\nshow_trash=1\n")
    else:
        screens = [desk / "desktop-items-0.conf"]

    def assert_desktop(wallpaper):
        assert sorted(desk.glob("desktop-items-*.conf")) == sorted(screens)
        for screen in screens:
            keys = _keys(screen)
            assert len(keys) == len({key.split("=", 1)[0] for key in keys})
            values = dict(key.split("=", 1) for key in keys)
            assert values.get("wallpaper") == str(wallpaper), f"wrong wallpaper in {screen.name}"
            assert {key: values.get(key) for key in _DESKTOP_APPEARANCE} == _DESKTOP_APPEARANCE
            if existing_screens:
                assert values["show_trash"] == "1"

    # Stock no-argument run, before the approved wallpaper exists, retains the legacy behavior.
    stock = box.run(THEME, SIGINT101_THEME_DIR=str(theme_dir))
    assert stock.returncode == 0, stock.stderr
    assert stock_wallpaper.read_bytes() == (THEME.parent / "sigint101-wallpaper.png").read_bytes()
    assert_desktop(stock_wallpaper)

    theme_dir.mkdir(parents=True)
    system_wallpaper.write_bytes(b"system artwork stand-in\n")
    if existing_screens:
        stock_wallpaper.write_bytes(b"leave this old wallpaper alone\n")
        (progress / "progress.sqlite3").write_bytes(b"learner progress\n")
        before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in progress.iterdir()}
    else:
        # Exercise fallback creation again, this time with no course data folder at all.
        screens[0].unlink()
        stock_wallpaper.unlink()
        progress.rmdir()
        before = None

    for _ in range(2):
        result = box.run(THEME, SIGINT101_THEME_DIR=str(theme_dir))
        assert result.returncode == 0, result.stderr
        assert_desktop(system_wallpaper)
        if before is None:
            assert not progress.exists()
        else:
            assert {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in progress.iterdir()} == (
                before
            )
