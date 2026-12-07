# ABOUTME: Pins the single course legal notice and its relative link from the README.
# ABOUTME: Checks retired clauses in named live course docs, not archives or third-party material.

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
NOTICE = REPO / "LEGAL-NOTICE.md"
README = REPO / "README.md"
NOTICE_LINK = "[Legal notice](LEGAL-NOTICE.md)"
NOTICE_TEXT = (
    "# Legal notice\n\n"
    "sigint-101 is software for learning about radio. You are responsible for how you use it.\n\n"
    "Before you receive, record, decode or transmit anything, make sure you follow the laws and "
    "regulations where you are,\n"
    "and the terms of any license you hold, such as an amateur radio license.\n\n"
    "The authors and contributors are not lawyers. This software gives no legal advice, and its "
    "authors and contributors\n"
    "accept no liability for how it is used.\n"
)

# Each phrase identifies course-written material to retire, not a word to ban in other sources.
LIVE_DOC_CLAUSES = {
    "README.md": ("learn the law and ethics of listening",),
    "CLAUDE.md": ("Teach law and ethics as knowledge", "Surface legal facts where relevant",
                  "on-ramp to licensed operation"),
    "STATUS.md": ("Part 15 asks more than a power limit", "teach the statute", "Part 15 conditions",
                  "show me the law"),
    ".claude/learnings.md": ("a named allowance for M5/M15's law",),
    "docs/audit/2026-11-02-curriculum.md": (
        "US devices run under 15.231", "No permit, no key, no secret",
    ),
}


def test_only_the_root_notice_has_the_approved_bytes():
    assert NOTICE.is_file(), "missing root LEGAL-NOTICE.md"
    assert NOTICE.read_bytes() == NOTICE_TEXT.encode("utf-8")
    # Catch a second standalone notice in the live documentation without reading vendor files
    # or archived evidence.
    notices = {
        path.relative_to(REPO).as_posix()
        for directory in (REPO, REPO / "docs", REPO / ".claude")
        for path in directory.glob("*.md")
        if re.fullmatch(r"legal[-_ ]?notice", path.stem, re.IGNORECASE)
    }
    assert notices == {"LEGAL-NOTICE.md"}, f"unexpected standalone notices: {notices}"


def test_readme_links_the_root_notice_by_its_literal_relative_path():
    readme = README.read_text(encoding="utf-8")
    assert readme.count(NOTICE_LINK) == 1, f"README must contain exactly one {NOTICE_LINK}"
    target = NOTICE_LINK.partition("](")[2][:-1]
    path = (README.parent / target).resolve()
    assert path == NOTICE and path.is_file(), (
        "README's legal notice link must resolve to the root file"
    )


@pytest.mark.parametrize("name", LIVE_DOC_CLAUSES)
def test_live_docs_omit_retired_course_legal_clauses(name):
    raw = (REPO / name).read_text(encoding="utf-8")
    prose = " ".join(raw.replace("’", "'").split()).casefold()
    retained = [clause for clause in LIVE_DOC_CLAUSES[name] if clause.casefold() in prose]
    assert not retained, f"{name} still contains retired legal clauses: {retained}"
    for paragraph in NOTICE_TEXT.split("\n\n")[1:]:
        assert " ".join(paragraph.split()).casefold() not in prose, (
            f"{name} repeats the notice instead of leaving it in {NOTICE.name}"
        )
