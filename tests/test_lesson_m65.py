# ABOUTME: Guards Meet the Orbic's pack, SIM and display lesson, and shared panel surfaces.
# ABOUTME: Shares Unit 15's copy and pack checks without loading an unshipped pack at import.

import re
from html import unescape
from pathlib import Path

from fastapi.testclient import TestClient

from sigint101.app import create_app
from sigint101.hardware import RadioProbe
from sigint101.lessons import load_lesson_file
from sigint101.rayhunter import RayhunterMonitor
from sigint101.units import get_unit, teaching_position
from tests.test_legal_surfaces_retired import RETIRED_LAW
from tests.test_lesson_m19 import (
    ADDRESS,
    ONLY_READS,
    RECEIVE_ONLY,
    _clauses,
    _learner_fields,
    _no_orbic,
    _orbic_talks,
    _says_nothing_is_sent,
    _sentences,
)
from tests.test_templates import _grid_tiles, _section, _tile_words

PACK_DIR = Path(__file__).resolve().parents[1] / "lesson_packs"
ORBIC_PACKS = {
    65: PACK_DIR / "65-meet-orbic.yaml",
    66: PACK_DIR / "66-rayhunter-web-page.yaml",
    67: PACK_DIR / "67-reading-the-result.yaml",
    68: PACK_DIR / "68-orbic-with-recon.yaml",
    69: PACK_DIR / "69-updating-rayhunter.yaml",
}
PACK = ORBIC_PACKS[65]
INTRO_STAGES = ("frame", "demo", "try", "predict", "observe", "explain")
CONSOLIDATION_STAGES = ("predict", "operate", "observe", "explain")
ORBIC_RAYHUNTER_VERSION = "v0.13.0"
ORBIC_DEVICE_UI_LEVEL = "subtle"
ORBIC_COLORBLIND_MODE = False

_LOCKOUT = re.compile(
    r"\b(?:locked|lockout|forbidden|prohibited)\b"
    r"|\byou (?:must|need to) (?:pair|connect|join|prove|answer|submit|record)\b"
    r"|\b(?:pair|connect|join|answer|submit|record)"
    r" (?:first|before (?:you )?(?:continu|proceed)\w*)\b"
    r"|\b(?:cannot|can't|unable to) (?:continue|proceed|advance|complete)\b", re.I)
_PRIVATE = re.compile(
    r"\b(?:reference Recon|Nomad|RC400L|Orbic Speed|RayCatcher|Kajeet|Verizon|Wireshark|macOS|"
    r"Windows|tailnet)\b|(?:/home/|/srv/|[A-Z]:\\Users\\)"
    r"|\b(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\b|\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b"
    r"|(?:\b(?:SSID|password|passphrase|admin password)\s*(?:=|:\s*[\"']?|is\s+[\"'])[^\s\"']+)"
    r"|\b(?:\d+\s*(?:%|percent\b)|\d[\d,.]*\s*(?:mAh|[KMG]B)\b)", re.I)


def _plain(text):
    return " ".join(text.translate(str.maketrans("’‑–", "'--")).split())


def _prose(lesson):
    return [_plain(text) for _, text in _learner_fields(lesson)]


def _assert_cues(text, *patterns):
    text = _plain(text)
    for pattern in patterns:
        assert re.search(pattern, text, re.I), f"missing {pattern!r} in {text!r}"


def _assert_copy_boundaries(lesson):
    from tests.test_lesson_reading_load import _check_unsealed_copy

    for field, text in _learner_fields(lesson):
        text = _plain(text)
        assert not _check_unsealed_copy(text), f"M{lesson.id} {field}: {text!r}"
        for guard in (_LOCKOUT, _PRIVATE, ADDRESS, RETIRED_LAW, RECEIVE_ONLY):
            match = guard.search(text)
            assert not match, f"M{lesson.id} {field}: {match[0]!r} in {text!r}"


def _assert_pack_contract(lesson, *, lid, slug, live, order=INTRO_STAGES):
    from tests.test_instrument_fit import wrapped_lines

    assert (lesson.id, lesson.slug) == (lid, slug)
    assert lesson.type == ("intro" if order == INTRO_STAGES else "consolidation")
    assert lesson.stage_order == order
    assert all(lesson.stages[stage].strip() for stage in order)
    assert lesson.hardware == (["orbic-rayhunter"] if live else [])
    assert lesson.panels == (["rayhunter"] if live else [])
    assert lesson.uses_rayhunter is lesson.needs_hardware is live
    assert lesson.tune is None and lesson.requires_tx is False
    assert lesson.predict_kind == "knowledge"
    assert not lesson.check
    assert len(lesson.answer) == 1 and len(lesson.choices) == 3
    assert len({choice["key"] for choice in lesson.choices}) == 3
    assert lesson.answer[0] in {choice["key"] for choice in lesson.choices}
    assert len(lesson.stages.get("frame", "").split()) <= 141
    explain = lesson.stages["explain"]
    assert len(explain.split()) <= 120
    assert explain.count("Takeaway:") == 1
    before, _, takeaway = _plain(explain).partition("Takeaway:")
    assert before.strip().endswith((".", "!", "?"))
    assert len(_sentences(takeaway.strip())) == 1 and takeaway.endswith((".", "!", "?"))
    for stage in set(order) & {"demo", "try", "operate", "observe"}:
        narration = lesson.stages[stage]
        assert len(narration.split()) <= 60, stage
        if live:
            lines = wrapped_lines(narration, 58)
            assert len(lines) <= 3 and max(map(len, lines)) <= 58, (stage, lines)
    _assert_copy_boundaries(lesson)


def _assert_key(lesson, key, position):
    assert lesson.answer == (key,)
    assert lesson.choices[position]["key"] == key


def _lesson_client(tmp_path, *, fetch=_no_orbic):
    return TestClient(create_app(
        pack_dir=PACK_DIR, data_dir=tmp_path, recordings_dir=tmp_path / "empty",
        probe=lambda: RadioProbe(False, "lsusb", "none"),
        rayhunter_factory=lambda: RayhunterMonitor(fetch=fetch),
    ))


def _assert_live_stage(html, stage):
    section = _section(html, stage)
    panel = re.search(r'<div\b[^>]*\bdata-rayhunter-panel\b[^>]*>', section)
    assert panel is not None, stage
    assert "decoder--fits-refusal" in panel[0], stage
    assert 'aria-label="Rayhunter recording status and warnings"' in panel[0]
    for direction in ("prev", "next"):
        button = re.search(rf'<button\b[^>]*\bdata-nav="{direction}"[^>]*>', section)
        assert button is not None and " disabled" not in button[0]
    assert "data-tune" not in section and "data-tx" not in section
    assert 'class="waterfall"' not in section
    return section


def _sim_status_is_not_certified(fields):
    subject = r"\b(?:quiet|green|recording|status line|no (?:alert|warning))\b"
    certifies = r"\b(?:means?|proves?|confirms?|certifies?|verifies?|tells you|shows?)\b"
    sim = r"\b(?:sim|(?:data |paid )?plan)\b"
    negative = r"\b(?:not|never|whether|nothing about)\b|n't\b"
    no_inits = r"\bsim\b.{0,40}\b(?:initiali[sz]\w*|activat\w*|unlock\w*)\s+(?:\w+\s+){0,3}bands\b"
    for text in fields:
        for sentence in _sentences(_plain(text)):
            if re.search(no_inits, sentence, re.I):
                return False
            for m in re.finditer(rf"({subject})([^.?!]{{0,50}}?)({certifies})([^.?!]*?{sim})",
                                 sentence, re.I):
                if not re.search(negative, m[2] + m[4], re.I):
                    # "Shows recording is on, not whether the SIM works" is also scoped.
                    return False
    return True


def test_m65_pack_is_a_valid_intro_lesson():
    assert PACK.is_file(), f"missing pack {PACK.name}"
    lesson = load_lesson_file(PACK)
    _assert_pack_contract(lesson, lid=65, slug="meet-orbic", live=True)


def test_m65_states_power_and_ergonomics_without_nannying():
    assert PACK.is_file(), f"missing pack {PACK.name}"
    lesson = load_lesson_file(PACK)
    frame, attempt, explain = (lesson.stages[name] for name in ("frame", "try", "explain"))
    assert len(frame.split()) <= 141
    assert len(re.findall(r"\bcomrade\b", frame, re.I)) == 1
    assert sum(len(re.findall(r"\bcomrade\b", text, re.I)) for text in _prose(lesson)) == 1
    _assert_cues(frame, r"own battery", r"separate USB-C (?:wall )?charger",
                 r"(?:support|rest|set|put).{0,45}\bRecon\b", r"Hold the Orbic hotspot\.")
    legend = [s for s in _sentences(_plain(frame)) if re.search(r"\b(?:green|blue|white|yellow|"
                                                               r"orange|red)\b", s, re.I)]
    assert len(legend) == 1, legend
    _assert_cues(legend[0], r"\bwhite\b", r"\blow\b", r"\bmedium\b", r"\bhigh\b")
    _assert_cues(attempt, r"\bPower\b.{0,25}\bwak\w*", r"\bPower\b.{0,35}\bselect\w*",
                 r"\bMenu\b.{0,30}\bcycl\w*", r"Wi-?Fi Info", r"\bpassword\b",
                 r"(?:network|Wi-?Fi) name|\bSSID\b", r"on (?:the |your )?(?:device|Orbic|screen)")
    _assert_cues(explain, r"(?:turn|power|switch).{0,23}\boff\b.{0,45}\bbefore\b.{0,30}\bcover\b")
    _assert_copy_boundaries(lesson)


def test_m65_describes_display_and_panel_honestly():
    assert PACK.is_file(), f"missing pack {PACK.name}"
    lesson = load_lesson_file(PACK)
    # Documented bench candidate, not a claim that the handed-over device was measured.
    palette = {"invisible": None, "subtle": ("green", "blue"),
               "demo": ("green", "blue"), "high-visibility": ("green", "blue")}
    capable = tuple(map(int, ORBIC_RAYHUNTER_VERSION.lstrip("v").split("."))) >= (0, 6, 0)
    colours = palette[ORBIC_DEVICE_UI_LEVEL]
    if colours:
        _assert_cues(lesson.stages["frame"], rf"\b{colours[ORBIC_COLORBLIND_MODE]}\b",
                     r"(?:recording|records).{0,32}(?:no warning|no alert)")
    if colours and capable:
        _assert_cues(lesson.stages["frame"], r"\bpatterns?\b", r"\bsupport\w*|when available")
    _assert_cues(" ".join(_prose(lesson)), r"(?:Recon|console|panel).{0,55}\bin words\b")
    _assert_cues(lesson.stages["demo"], r"(?:no warning|no alert|empty)", r"\bUNAVAILABLE\b",
                 r"(?:no|failed|couldn't|cannot|can't).{0,24}(?:live read|reach|read|answer)",
                 r"Next step")
    _assert_cues(lesson.stages["observe"], r"\brecord\w*", r"\bSIM\b|\bplan\b")


def test_m65_teaches_inactive_sim_honestly():
    assert PACK.is_file(), f"missing pack {PACK.name}"
    lesson = load_lesson_file(PACK)
    _assert_key(lesson, "p-and-r", 1)
    assert len(lesson.choices) == 3
    assert lesson.choices[2]["label"] == "P, Q and R alike"
    _assert_cues(lesson.choices[0]["label"], r"paid|pay|billed|plan|subscription")
    _assert_cues(lesson.stages["predict"], r"\bSIM\b", r"(?:no|without|inactive).{0,25}"
                 r"(?:plan|service)|unpaid")
    _assert_cues(lesson.stages["explain"], r"\b(?:seated|insert\w*|in place)\b",
                 r"\b(?:signall?ing|talk\w* to (?:cell )?towers)\b",
                 r"\b(?:without|no|not|unpaid)\b.{0,36}\b(?:paid|plan|payment)\b",
                 r"(?:without|no).{0,25}\bSIM\b.{0,60}\bbroadcasts?\b|"
                 r"\bbroadcasts?\b.{0,60}\bwithout\b.{0,25}\bSIM\b",
                 r"(?:checks?|rules?).{0,30}(?:miss|not run|don't run|may not|depend\w*)")
    _assert_cues(lesson.stages["explain"], r"(?:record\w*|line|status).{0,40}"
                 r"\b(?:not|never|doesn't|cannot|can't)\b.{0,35}\b(?:SIM|plan)\b")
    assert _sim_status_is_not_certified(_prose(lesson))
    assert not _sim_status_is_not_certified(["A green line confirms the SIM is working."])
    assert not _sim_status_is_not_certified(["Quiet recording proves your data plan works."])
    assert _sim_status_is_not_certified([
        "A green line tells you it is recording, not whether your SIM works.",
        "Recording does not verify your plan.",
    ])


def test_m65_uses_rayhunter_panel_and_orbic_badge_without_sdr_tune(tmp_path):
    assert PACK.is_file(), f"missing pack {PACK.name}"
    lesson = load_lesson_file(PACK)
    _assert_pack_contract(lesson, lid=65, slug="meet-orbic", live=True)
    with _lesson_client(tmp_path) as client:
        page = client.get("/lesson/65")
        assert page.status_code == 200
        for stage in ("demo", "try", "observe"):
            _assert_live_stage(page.text, stage)
        assert 'type="radio" name="prediction"' in _section(page.text, "predict")
        unit = client.get("/unit/15")
        assert unit.status_code == 200
        tile = next((inner for tag, inner in _grid_tiles(unit.text) if 'href="/lesson/65"' in tag),
                    None)
        assert tile is not None and '<span class="tile__need">Orbic</span>' in tile


def test_m65_never_calls_link_receive_only_and_prints_no_credentials():
    assert PACK.is_file(), f"missing pack {PACK.name}"
    lesson = load_lesson_file(PACK)
    _assert_copy_boundaries(lesson)
    sentences = [sentence for field in _prose(lesson) for sentence in _sentences(field)]
    assert any(_orbic_talks(s) for s in sentences)
    assert any(re.search(r"\b(?:console|Recon|panel)\b", s, re.I) and ONLY_READS.search(s)
               for s in sentences)
    claims = [clause for sentence in sentences for clause in _clauses(sentence)
              # Receiving broadcast nouns without a SIM is not a claim about sending them.
              if _says_nothing_is_sent(re.sub(r"\b(?:some|tower|LTE|4G) broadcasts?\b", "",
                                              clause, flags=re.I))]
    assert not claims, claims


def test_m65_tile_renders_in_unit_15_with_orbic_badge(tmp_path):
    with _lesson_client(tmp_path) as client:
        unit = client.get("/unit/15")
        assert unit.status_code == 200
        assert 'href="/lesson/65"' in unit.text, "Unit 15 lists the loaded L65 pack"
        home = client.get("/")
        assert home.status_code == 200
    home_tile = next((inner for tag, inner in _grid_tiles(home.text) if 'href="/unit/15"' in tag),
                     None)
    assert home_tile is not None
    assert _tile_words(home_tile, "name") == "Orbic + Rayhunter"
    assert '<rect x="4" y="12" width="16" height="9" rx="2"/>' in home_tile
    links = [(int(m[1]), inner) for tag, inner in _grid_tiles(unit.text)
             if (m := re.search(r'\bhref="/lesson/(\d+)"', tag))]
    expected_ids = [lid for lid in get_unit(15).lesson_ids if lid in ORBIC_PACKS]
    assert [lid for lid, _ in links] == expected_ids
    for lid, tile in links:
        assert _tile_words(tile, "code") == f"L{teaching_position(lid)}"
        badges = re.findall(r'<span class="tile__need">([^<]*)</span>', tile)
        assert list(map(unescape, badges)) == (["Orbic"] if lid in (65, 66, 68) else [])
