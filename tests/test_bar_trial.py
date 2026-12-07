# ABOUTME: Pins the kiosk's status-bar trial sizes and unchanged layout tokens.
# ABOUTME: Guards render checks against carrying over the previous touch and bar bounds.

import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

OLD_RENDER_BOUND = re.compile(
    r"(?:>=|<=|<|>|===)\s*7[245]\b|\b7[25]\s*<=|\brange\(\s*72\s*,|=\s*72\b|\b35\.5\b"
)
EXEMPT_RENDER_BOUNDS = (
    ("render_solo.py", "reading.clientHeight >= 72", "Minimum visible reading area, not a key"),
    ("render_figure.py", 'ov["closeH"] == 72',
     "The .exam-figure__close rule fixes height at 72px (sigint101/static/app.css:2726-2729)"),
)


def test_app_declares_the_trial_bar_and_touch_sizes():
    css = (REPO / "sigint101" / "static" / "app.css").read_text(encoding="utf-8")
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    app = re.search(r"^\.app\s*\{([^{}]*)\}", css, re.M)
    assert app is not None, "missing standalone .app rule"
    tokens = dict(re.findall(r"(--[\w-]+)\s*:\s*([^;]+)", app[1]))
    expected = {"--bar-h": "56px", "--touch": "64px", "--rail-h": "37px", "--gutter": "18px"}
    assert {token: tokens.get(token, "").strip() for token in expected} == expected


def test_render_checks_retire_the_old_bar_and_key_bounds():
    stale = []
    for tool in sorted((REPO / "tools" / "render").glob("*.py")):
        for number, line in enumerate(tool.read_text(encoding="utf-8").splitlines(), 1):
            if not OLD_RENDER_BOUND.search(line):
                continue
            if any(tool.name == file and fragment in line
                   for file, fragment, _reason in EXEMPT_RENDER_BOUNDS):
                continue
            stale.append(f"{tool.relative_to(REPO)}:{number}: {line.strip()}")
    assert not stale, "Old render bounds remain:\n" + "\n".join(stale)
