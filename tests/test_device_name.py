# ABOUTME: Pins the word the course uses for its own radio computer: the Nomad.
# ABOUTME: "Recon" stays only inside the maker's full name, "Nomad 2 Recon" or "Recon Edition".

import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SEEN = ("lesson_packs/", "sigint101/", "README.md", "PRODUCT.md", "DESIGN.md", "SECURITY.md",
        "docs/curriculum/", "docs/quickstart.md", "docs/flipper-apps.md", "deploy/", "CLAUDE.md")
TEXT = {".yaml", ".py", ".html", ".js", ".css", ".md", ".json", ".svg", ".sh"}
OLD_WORD = re.compile(r"(?<!Nomad 2 )(?<!Nomad 2, )\bRecon\b(?! Edition)")


def test_what_a_person_reads_says_nomad():
    listed = subprocess.run(["git", "ls-files", "-z", *SEEN], cwd=REPO,
                            capture_output=True, text=True, check=True).stdout.split("\0")
    texts = [path for path in listed if Path(path).suffix in TEXT]
    assert any(path.startswith("lesson_packs/01-") for path in texts)
    left = {path: count for path in texts
            if (count := len(OLD_WORD.findall((REPO / path).read_text(encoding="utf-8"))))}
    assert left == {}


def test_lesson_one_opens_with_the_nomad():
    first = (REPO / "lesson_packs/01-see-the-invisible.yaml").read_text(encoding="utf-8")
    assert "The Nomad is the computer and radio you’re using." in first
