# ABOUTME: Guards Long Turbo bench facts in L28 and NOAA APT 2025 status in L24.
# ABOUTME: Verifies the claims, D16 non-lockout framing, and primary sources in each pack's YAML.

import re
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import yaml

from sigint101.lessons import load_lesson_file
from tests.test_lesson_m65 import ORBIC_PACKS
from tests.test_lesson_m65 import ORBIC_RAYHUNTER_VERSION as ORBIC_DISPLAY_VERSION
from tests.test_lesson_m69 import ORBIC_RAYHUNTER_VERSION as ORBIC_NOTICE_VERSION

PACK_DIR = Path(__file__).resolve().parent.parent / "lesson_packs"
PACK_M24 = PACK_DIR / "24-noaa-apt.yaml"
PACK_M28 = PACK_DIR / "28-meshtastic.yaml"

LONGTURBO_500 = re.compile(
    r"\blong\s*turbo\b[^.?!]*\b500\s*kHz\b|\b500\s*kHz\b[^.?!]*\blong\s*turbo\b", re.I)
BENCH_LONG_TURBO = re.compile(r"\b(?:recon|bench|kit|box)\b[^.?!]*\blong\s*turbo\b", re.I)
LOCKOUT_PHRASE = re.compile(
    r"\byou\s+(?:may|must|can)\s+not\b|\byou\s+cannot\b|\bforbidden\b", re.I)

# --- NOAA APT 2025 passivation & Meteor-M LRPT 137.900 MHz interim honesty ---------------------

NO_NOAA_SINCE_AUG_2025 = re.compile(
    r"\bno\s+noaa\b[^.?!]*\bapt\b[^.?!]*\b(?:august|aug\.?)\s+2025\b", re.I)
NOAA_DATES = (
    re.compile(r"\bnoaa[\s-]*18\b[^.;)]*\b(?:6\s+june|june\s+6)\b", re.I),
    re.compile(r"\bnoaa[\s-]*19\b[^.;)]*\b(?:13\s+august|august\s+13)\b", re.I),
    re.compile(r"\bnoaa[\s-]*15\b[^.;)]*\b(?:19\s+august|august\s+19)\b", re.I),
)
LIVE_APT_PROMISE = re.compile(
    r"\bsatdump\s+decodes\s+it\s+live\b"
    r"|\bpanel\s+stays\s+empty\s+until\s+you\s+aim\b", re.I)
LABELLED_RECORDING = re.compile(r"\blabel(l)?ed\s+recording\b", re.I)
METEOR_LRPT_137900 = re.compile(
    r"\bmeteor[\s-]*m\b[^.?!]*\blrpt\b[^.?!]*\b137\.900\s*MHz\b[^.?!]*\bdecoder\b", re.I)


def _raw_pack(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _learner_prose(lesson) -> str:
    return " ".join([lesson.concept, *lesson.stages.values(), lesson.verdict])


def _preset_sentences(text: str) -> list:
    return [s for s in re.split(r"(?<=[.?!])\s+", text)
            if re.search(r"\b(?:15\.247|15\.249|long\s*turbo|long\s*fast)\b", s, re.I)]


def _check_apt_honesty(text: str) -> list:
    """Return missing/broken items for the L24 NOAA APT 2025 status and Meteor LRPT handoff."""
    issues = []
    if not NO_NOAA_SINCE_AUG_2025.search(text):
        issues.append(
            "missing plain statement that no NOAA satellite transmitted APT since Aug 2025"
        )
    if not re.search(r"\bnesdis\b", text, re.I):
        issues.append("missing NESDIS attribution")
    for idx, pat in enumerate(NOAA_DATES, 1):
        if not pat.search(text):
            issues.append(f"missing NOAA decommission date #{idx}")
    if LIVE_APT_PROMISE.search(text):
        issues.append("still promises a live APT pass will decode/fill the panel")
    if not LABELLED_RECORDING.search(text):
        issues.append("missing labelled recording note for APT")
    if not METEOR_LRPT_137900.search(text):
        issues.append("missing Meteor-M LRPT on 137.900 MHz once its decoder lands")
    return issues


def _source_urls(raw: dict) -> list:
    sources = raw.get("sources")
    if not isinstance(sources, list):
        return []
    return [str(entry.get("url", "")) for entry in sources if isinstance(entry, dict)]


# --- Both-directions unit probes (defect restatements fail; fair rewordings pass) --------------


def test_apt_honesty_probe_rejects_defects_and_accepts_rewordings():
    old_promise = (
        "satdump decodes it live. NOAA-15, NOAA-18 and NOAA-19 were decommissioned in 2025. "
        "The panel stays empty until you aim at a predicted pass of Meteor-M near 137.9 MHz."
    )
    fair_rewording = (
        "No NOAA bird has sent APT since August 2025 (NESDIS: NOAA-18 June 6, NOAA-19 August 13, "
        "NOAA-15 August 19, 2025). APT will come from a labelled recording; the live pass will be "
        "Meteor-M LRPT on 137.900 MHz once its decoder is wired."
    )
    assert _check_apt_honesty(old_promise)
    assert _check_apt_honesty(fair_rewording) == []


CALLS_8DBM_THE_GRANT = re.compile(
    r"\b8\s*dBm\s+(?:fcc\s+)?grant\b"
    r"|\b(?:fcc\s+)?grant\s+(?:of|is|at|:)\s+8\s*dBm\b"
    r"|\b8\s*dBm\s+is\s+(?:the|its)\s+(?:module['’]?s\s+)?(?:fcc\s+)?grant\b",
    re.I,
)

def _check_m28_bench_setup(text: str) -> list:
    """Keep the technical preset and bench ceiling without the old operating-law lesson."""
    issues = []
    if not LONGTURBO_500.search(text):
        issues.append("missing Long Turbo 500 kHz")
    if not BENCH_LONG_TURBO.search(text):
        issues.append("missing the bench radio's Long Turbo setup")
    if not re.search(r"\b8\s*dBm\b", text):
        issues.append("missing 8 dBm transmit power setting")
    if not re.search(r"\bprovision\w*\b", text, re.I):
        issues.append("missing provisioning attribution for 8 dBm")
    if re.search(r"\blesson\s+0?5\b|\bFCC\s+grant\b|\bPart\s+15\b", text, re.I):
        issues.append("retained operating-law copy or link to M5")
    for sentence in _preset_sentences(text):
        if LOCKOUT_PHRASE.search(sentence):
            issues.append(f"lockout phrasing in preset text: {sentence!r}")
    return issues


def test_m28_bench_setup_probe_rejects_defects_and_accepts_rewordings():
    fair = ("The reference Recon runs Long Turbo (500 kHz). "
            "Bench provisioning limits transmit power to 8 dBm.")
    assert _check_m28_bench_setup(fair) == []
    assert _check_m28_bench_setup(fair.replace("8 dBm", "30 dBm"))
    assert _check_m28_bench_setup(fair + " See Lesson 05 for the FCC grant.")
    assert _check_m28_bench_setup(fair + " The preset is permitted under Part 15.")


def test_no_lesson_calls_8dbm_the_fcc_grant():
    # The E22-900M22S module's FCC grant is ~9 dBm at 500 kHz; 8 dBm is the provisioned ceiling
    # kept below it. No shipped lesson may call 8 dBm the grant itself.
    for path in sorted(PACK_DIR.glob("*.yaml")):
        lesson = load_lesson_file(path)
        choice_labels = [str(c.get("label", "")) for c in (lesson.choices or [])]
        prose = " ".join([_learner_prose(lesson), *choice_labels])
        match = CALLS_8DBM_THE_GRANT.search(prose)
        assert not match, f"{path.name} calls 8 dBm the FCC grant: {match.group(0)!r}"


# --- Shipped pack checks (fail on main, pass after edits) --------------------------------------


def test_m28_explains_the_long_turbo_bench_setup_without_law():
    lesson = load_lesson_file(PACK_M28)
    issues = _check_m28_bench_setup(_learner_prose(lesson))
    assert issues == [], f"{PACK_M28.name}: {issues}"


def test_m28_cites_meshtastic_for_technical_preset_facts():
    urls = _source_urls(_raw_pack(PACK_M28))
    assert any("meshtastic.org" in u for u in urls), f"{PACK_M28.name}: missing meshtastic.org URL"


def test_m24_honestly_states_noaa_apt_end_and_meteor_handoff():
    lesson = load_lesson_file(PACK_M24)
    issues = _check_apt_honesty(_learner_prose(lesson))
    assert issues == [], f"{PACK_M24.name}: {issues}"


def test_m24_cites_nesdis_and_meteor_sources():
    urls = _source_urls(_raw_pack(PACK_M24))
    assert any("nesdis.noaa.gov" in u for u in urls), "L24: missing NESDIS source URL"
    assert any("oscar.wmo.int" in u and "meteor_m" in u for u in urls), (
        "L24: missing WMO OSCAR Meteor-M source URL"
    )


@pytest.mark.parametrize("lesson_id", ORBIC_PACKS)
def test_orbic_pack_has_a_primary_source_list(lesson_id):
    path = ORBIC_PACKS[lesson_id]
    assert path.is_file(), f"missing pack {path.name}"
    sources = _raw_pack(path).get("sources")
    assert isinstance(sources, list) and sources, path.name
    docs = {"efforg.github.io": "/rayhunter/", "eff.org": "/deeplinks/",
            "www.eff.org": "/deeplinks/", "github.com": "/efforg/rayhunter/",
            "ss7.vzw.com": "/is/content/", "www.verizon.com": "/support/"}
    tags = set()
    hosts = set()
    for source in sources:
        assert isinstance(source, dict)
        assert isinstance(source.get("title"), str) and source["title"].strip(), source
        assert isinstance(source.get("url"), str)
        url = urlsplit(source["url"])
        assert url.scheme == "https" and url.hostname in docs
        assert url.username is None and url.password is None and url.port in (None, 443)
        assert url.path.casefold().startswith(docs[url.hostname].casefold())
        hosts.add(url.hostname)
        if url.hostname == "github.com":
            match = re.match(r"/efforg/rayhunter/(?:releases/tag|blob|tree)/(v\d+\.\d+\.\d+)\b",
                             url.path, re.I)
            if match:
                tags.add(match[1])
        read = str(source.get("read", ""))
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", read)
        try:
            date.fromisoformat(read)
        except ValueError:
            pytest.fail(f"not a calendar read date: {read}")
    assert hosts & {"efforg.github.io", "eff.org", "www.eff.org", "github.com"}
    if lesson_id == 65:
        assert ORBIC_DISPLAY_VERSION in tags
    if lesson_id == 67:
        assert tags, "the analyzer behavior needs a version-tagged Rayhunter source"
    if lesson_id == 69:
        assert ORBIC_NOTICE_VERSION in tags
