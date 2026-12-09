# ABOUTME: Pins the shipped boot and desktop art and the Plymouth theme contract.
# ABOUTME: Checks PNG headers and hashes offline without image-rendering dependencies.

import configparser
import hashlib
import re
import struct
import unittest
from pathlib import Path

DESKTOP = Path(__file__).resolve().parents[1] / "deploy/desktop"
PLYMOUTH = DESKTOP / "plymouth"
THEME = PLYMOUTH / "sigint"
SPLASH_SHA256 = "8ec0e491e57c76425978857836b351b5b787aa58f33b90dbfd7013c1e1e215b1"
WALLPAPER_SHA256 = "8ec0e491e57c76425978857836b351b5b787aa58f33b90dbfd7013c1e1e215b1"
STOCK_SHA256 = "9d63786958f3808d96434d72315055e0c96ffc36188332f4667f3835c563b23f"


def test_boot_theme_ships_early_display_module():
    provision = (DESKTOP.parent / "provision.sh").read_text(encoding="utf-8")
    assignments = re.findall(r"^BOOT_EARLY_DISPLAY_MODULE=.*$", provision, re.MULTILINE)
    assert len(assignments) == 1 and re.fullmatch(
        r'BOOT_EARLY_DISPLAY_MODULE="vc4"(?:[ \t]+#.*)?[ \t]*', assignments[0],
    ), 'expected one top-level BOOT_EARLY_DISPLAY_MODULE="vc4" assignment'

    readme = (PLYMOUTH / "README.md").read_text(encoding="utf-8")
    assert "mkinitramfs -d" in readme
    assert "conf/conf.d/sigint101-early-vc4" in readme


class TestBootTheme(unittest.TestCase):
    def assert_panel_png(self, path, digest):
        assert path.is_file(), f"missing shipped PNG: {path.name}"
        data = path.read_bytes()
        assert data.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR") and len(data) >= 33
        assert struct.unpack_from(">II", data, 16) == (800, 480)
        assert hashlib.sha256(data).hexdigest() == digest

    def test_splash_matches_approved_panel_art(self):
        self.assert_panel_png(THEME / "splash.png", SPLASH_SHA256)

    def test_boot_wallpaper_matches_approved_art_without_replacing_stock(self):
        assert hashlib.sha256((DESKTOP / "sigint101-wallpaper.png").read_bytes()).hexdigest() == (
            STOCK_SHA256
        )
        self.assert_panel_png(DESKTOP / "boot-theme-wallpaper.png", WALLPAPER_SHA256)

    def test_theme_descriptor_has_exact_sigint_fields(self):
        path = THEME / "sigint.plymouth"
        assert path.is_file(), "missing sigint.plymouth descriptor"
        raw = path.read_bytes()
        assert b"\r" not in raw and raw.endswith(b"\n")
        ini = configparser.ConfigParser(interpolation=None)
        ini.optionxform = str
        ini.read_string(raw.decode("utf-8"))
        assert not ini.defaults()
        assert {section: dict(ini[section]) for section in ini.sections()} == {
            "Plymouth Theme": {
                "Name": "SIGINT",
                "Description": "Degraded phosphor terminal",
                "ModuleName": "script",
            },
            "script": {
                "ImageDir": "/usr/share/plymouth/themes/sigint",
                "ScriptFile": "/usr/share/plymouth/themes/sigint/sigint.script",
            },
        }

    def test_theme_centres_only_the_prerendered_splash(self):
        assert not [p for p in DESKTOP.rglob("*") if p.suffix.lower() in {".ttf", ".otf"}]
        assert not list(DESKTOP.rglob("make_splash.py"))
        path = THEME / "sigint.script"
        assert path.is_file(), "missing sigint.script"
        script = re.sub(r"/\*.*?\*/|//[^\n]*", "", path.read_text(), flags=re.DOTALL)
        assert re.search(r'\bImage\s*\(\s*"splash\.png"\s*\)', script)
        assert not re.search(r"\bSet(?:UpdateStatus|DisplayMessage|Message)Function\b", script)
        assert not re.search(r"\bImage\s*\.\s*Text\s*\(", script)
        assert re.search(r"\.SetPosition\s*\(", script) or all(
            re.search(rf"\.Set{axis}\s*\(", script) for axis in "XY"
        )
        for dimension in ("Width", "Height"):
            window = rf"Window\s*\.\s*Get{dimension}\s*\(\s*\)"
            image = rf"(?!Window\b)\w+\s*\.\s*Get{dimension}\s*\(\s*\)"
            window_values = [window, *re.findall(rf"\b(\w+)\s*=\s*{window}", script)]
            image_values = [image, *re.findall(rf"\b(\w+)\s*=\s*{image}", script)]
            difference = rf"(?:{'|'.join(window_values)})\s*-\s*(?:{'|'.join(image_values)})"
            assert re.search(rf"\(\s*{difference}\s*\)\s*(?:/\s*2\b|\*\s*0\.5\b)", script), (
                f"no centered {dimension.lower()} offset for the splash"
            )

    def test_readme_records_the_pixels_provenance(self):
        path = PLYMOUTH / "README.md"
        assert path.is_file(), "missing Plymouth artwork provenance README"
        readme = path.read_text(encoding="utf-8")
        assert re.search(r"\b1280\s*[x×]\s*720\b", readme)
        assert "c5ae52d62c0ac19d0d9b608434dd307a7fdac9e240493d299a43f68b1e7b7641" in readme
        assert re.search(r"\bcent(?:re|er)[\s-]+crop", readme, re.IGNORECASE)
        assert re.search(r"\b40,\s*0,\s*1240,\s*720\b", readme)
        assert re.search(r"\b1200\s*[x×]\s*720\b", readme)
        assert re.search(r"\blanczos\b[^\n]*\b800\s*[x×]\s*480\b", readme, re.IGNORECASE)
        assert re.search(r"\bPillow\s+11\.1\.0\b", readme)
        assert re.search(r"\b(?:picture|art(?:work)?)\b[^\n]*\bSIGINT\b", readme, re.IGNORECASE)
        assert re.search(r"\bno\s+host\s*name\b", readme, re.IGNORECASE)
        assert re.search(rf"splash\.png[^\n]*800\s*[x×]\s*480[^\n]*{SPLASH_SHA256}", readme)
        assert re.search(
            rf"boot-theme-wallpaper\.png[^\n]*800\s*[x×]\s*480[^\n]*{WALLPAPER_SHA256}",
            readme,
        )
