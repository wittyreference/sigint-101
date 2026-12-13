# ABOUTME: Unit, integration and end-to-end tests for Lesson 75 "Compare two receivers" (Unit 16).
# ABOUTME: Covers independent Wi-Fi sources, baseline vs changes, 3x58 fit, M18 parity, and routes.

from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient

from sigint101 import flock as flock_mod
from sigint101.childproc import ChildWatch
from sigint101.flock import (
    FLOCK_SOURCE_ENV,
    FLOCK_SOURCE_MARAUDER,
    MARAUDER_TTY_ENV,
    FlockDetector,
    FlockUnavailable,
    MarauderFlockDetector,
    configured_flock_detector,
)
from sigint101.lessons import REQUIRED_STAGES
from tests.test_instrument_fit import BAND_MAX_LINES, BAND_WIDTH, wrapped_lines
from tests.test_lesson_m18 import MARAUDER_ONLY, WLAN1_ONLY
from tests.test_lesson_m41 import _assert_ordered, _check_teaching_order
from tests.test_lesson_m73 import (
    PACK_DIR,
    check_common_pack_contracts,
    drive_lesson_through_routes,
    learner_texts,
    make_test_app,
)
from tests.test_lesson_m73 import read_pack as _read_pack
from tests.test_lesson_m73 import read_raw as _read_raw
from tests.test_templates import _section

PACK = PACK_DIR / "75-compare-flock-receivers.yaml"

# Documented bench reference baseline from docs/quickstart.md:57 (non-learner YAML comment).
FLOCK_COMPARISON_HUB = "self-powered USB hub"


def read_pack(pack: Path = PACK, lesson_id: int = 75):
    return _read_pack(pack, lesson_id)


def read_raw(pack: Path = PACK, lesson_id: int = 75) -> dict:
    return _read_raw(pack, lesson_id)


__all__ = ["PACK_DIR", "PACK", "read_pack", "read_raw", "learner_texts"]


def _unexpected_call(*args, **kwargs):
    raise AssertionError(f"unexpected external spawn/serial call: {args!r} {kwargs!r}")


def _fake_available_tool(name: str) -> str:
    return f"/usr/bin/{name}"


class _LiveFlockDouble:
    """Factory-boundary Flock double supplying status JSON and address-free test-only rows."""

    def __init__(
        self,
        *,
        tool: str = "tcpdump",
        interface: str = "wlan1",
        rows: list[dict] | None = None,
        command: str | None = None,
    ):
        self.tool = tool
        self.interface = interface
        self._rows = list(rows or [])
        self._command = command
        self._running = False
        self.watch = ChildWatch(tool)

    @property
    def running(self) -> bool:
        return self._running

    def start(self) -> None:
        self._running = True

    def stop(self) -> None:
        self._running = False

    def live_command(self) -> str | None:
        return self._command if self._running else None

    def detections(self, limit: int | None = None) -> list[dict]:
        rows = list(self._rows)
        return rows[:limit] if limit is not None else rows

    def set_rows(self, rows: list[dict]) -> None:
        self._rows = list(rows)


class _StoppedFlockDouble(_LiveFlockDouble):
    """Factory-boundary Flock double whose child stopped unexpectedly (STOPPED + retry)."""

    def __init__(self, reason: str = "tcpdump stopped (exit 1)", *, tool: str = "tcpdump"):
        super().__init__(tool=tool)
        self._reason = reason
        self.watch.reason = reason

    def start(self) -> None:
        raise FlockUnavailable(self._reason)


def _address_free_row(count: int) -> dict:
    return {
        "mac": "",
        "oui": "test-prefix",
        "tier": 2,
        "rule": "OUI match",
        "ssid": None,
        "count": count,
        "last_seen": 1.0,
    }


# --- semantic validators (paired fair rewordings vs false claims) -----------------------------

_RECON_WIFI_ONLY_RE = re.compile(
    r"\bpanel\b[^.?!]*\b(?:recon's\s+wi-?fi\s+radio|reads?\s+wi-?fi\s+only)\b",
    re.I,
)
_OPTIONAL_HANDHELD_BLE_RE = re.compile(
    r"\bhandheld\b[^.?!]*\b(?:may|can)\b[^.?!]*\b(?:bluetooth|ble)\b[^.?!]*\bfirmware\b",
    re.I,
)
_DIFF_REASONS_RE = (
    re.compile(r"\bdifferent\s+(?:wi-?fi\s+)?channels?\b", re.I),
    re.compile(r"\bdifferent\s+times?\b", re.I),
    re.compile(r"\bdifferent\s+rules?\b", re.I),
)
_QUIET_UNKNOWN_RE = re.compile(
    r"\btwo\s+quiet\s+receivers\b[^.?!]*\b(?:presence\s+of\s+a\s+camera\s+unknown|"
    r"does\s+not\s+prove\s+no\s+camera)\b",
    re.I,
)
_FALSE_SHARED_OR_BLE_PANEL_RE = re.compile(
    r"\bpanel\s+(?:mirrors?|copies|reads?)\s+(?:the\s+)?handheld\b"
    r"|\bpanel\s+(?:reads?|detects?|shows?)\s+(?:bluetooth|ble)\b"
    r"|\b(?:both|two)\s+radios?\s+always\s+(?:match|agree)\b"
    r"|\btwo\s+quiet\s+receivers\s+(?:confirm|prove)\s+no\s+camera\b",
    re.I,
)


def _check_m75_independent_sources(concept: str, explain: str) -> list[str]:
    issues = []
    combined = " ".join((concept, explain))
    if not re.search(r"\bown\s+radio\b", concept, re.I):
        issues.append("concept must state each device listens with its own radio")
    if not _RECON_WIFI_ONLY_RE.search(explain):
        issues.append("explain must state the Flock panel reads only the Recon's Wi-Fi radio")
    if not re.search(r"\bpanel\s+reads?\s+wi-?fi\s+only\b", explain, re.I):
        issues.append("explain must state the panel reads Wi-Fi only (no BLE)")
    if not _OPTIONAL_HANDHELD_BLE_RE.search(explain):
        issues.append("explain must keep handheld Bluetooth clues conditional on firmware")
    for pattern in _DIFF_REASONS_RE:
        if not pattern.search(explain):
            issues.append(f"explain missing disagreement cause matching {pattern.pattern!r}")
    if not _QUIET_UNKNOWN_RE.search(explain):
        issues.append("explain must state two quiet receivers leave camera presence unknown")
    if _FALSE_SHARED_OR_BLE_PANEL_RE.search(combined):
        issues.append("falsely merges sources, gives panel BLE, or treats silence as proof")
    return issues


_EARLIER_SESSION_ROWS_RE = re.compile(
    r"\brows?\b[^.?!]*\b(?:stay|remain|carry\s+over)\b[^.?!]*\bearlier\b[^.?!]*\bsession\b",
    re.I,
)
_NO_TIMESTAMP_RE = re.compile(r"\bno\s+time\s*stamp\b", re.I)
_RISING_COUNT_CHANGE_RE = re.compile(
    r"\b(?:rising\s+count|count\s+that\s+rises)\b[^.?!]*\b(?:new\s+matches|change|new\s+row)\b"
    r"|\bnew\s+flock\s+row\s+or\s+a\s+count\s+that\s+rises\b",
    re.I,
)
_FRESH_BASELINE_RE = re.compile(
    r"\breconnect\b[^.?!]*\bfresh\s+baseline\b|\bfresh\s+baseline\b[^.?!]*\breconnect\b",
    re.I,
)
_FALSE_BASELINE_OR_NUM_REF_RE = re.compile(
    r"\bevery\s+row\s+(?:shown\s+)?arrived\s+during\s+this\s+stage\b"
    r"|\bpanel\s+shows?\s+(?:a\s+)?time\s*stamp\b"
    r"|\b(?:rising count|from 3 to 5)\b[^.?!]*\b(?:shows?|means|is)\s+two\s+(?:more\s+)?cameras\b"
    r"|\b(?:lesson\s+18|L18|M18)\b",
    re.I,
)


def _check_m75_baseline_and_changes(observe: str, explain: str) -> list[str]:
    issues = []
    combined = " ".join((observe, explain))
    if not _EARLIER_SESSION_ROWS_RE.search(explain):
        issues.append("explain must note existing rows can stay from earlier in the session")
    if not _NO_TIMESTAMP_RE.search(explain):
        issues.append("explain must note the panel shows no time stamp")
    if not (_RISING_COUNT_CHANGE_RE.search(observe) and _RISING_COUNT_CHANGE_RE.search(explain)):
        issues.append("observe and explain must point to a new row or rising count as new matches")
    if not _FRESH_BASELINE_RE.search(explain):
        issues.append("explain must instruct taking a fresh baseline after a reconnect")
    if "The Camera's Fingerprint" not in explain:
        issues.append("explain must point to The Camera's Fingerprint by title")
    if _FALSE_BASELINE_OR_NUM_REF_RE.search(combined):
        issues.append("falsely treats cumulative rows as fresh, claims timestamps, or cites L18")
    return issues


def _assert_flock_section_matches_wifi(html: str, stage: str, *, tool: str) -> None:
    section = _section(html, stage)
    assert section, f"missing stage section {stage!r}"
    assert 'class="instrument instrument--decode"' in section
    assert 'class="decoder decoder--fits-refusal" data-flock-panel' in section
    assert f"{tool} &middot; Flock detector" in section
    assert "data-command" in section
    assert "data-flock-badge" in section
    assert "data-flock-list" in section
    assert "data-flock-empty" in section
    assert 'class="tune tune--fixed"' in section
    assert "2.4<span>GHz</span>" in section
    assert "Wi-Fi &middot; monitor mode, receive-only" in section
    assert 'data-nav="next"' in section and "Next step" in section


def _assert_flock_predict_matches_wifi(html: str, *, tool: str) -> None:
    predict = _section(html, "predict")
    assert predict, "missing predict section"
    assert "instrument--frozen" in predict
    assert "DEVICES HIDDEN" in predict
    assert "<small>Predict first</small>" in predict
    assert f"{tool} &middot; monitor mode &middot; 2.4 GHz Wi-Fi" in predict
    assert "data-flock-panel" not in predict


# --- tests ------------------------------------------------------------------------------------


def test_flock_panel_reads_only_reference_recon_wifi():
    fair_concept = "The handheld and the Recon each listen with their own radio."
    fair_explain = (
        "The Flock panel shows matches from the Recon's Wi-Fi radio. The radios can listen on "
        "different channels or at different times and use different rules. The handheld may also "
        "hear Bluetooth clues, depending on firmware. The panel reads Wi-Fi only. "
        "Two quiet receivers leave the presence of a camera unknown."
    )
    assert _check_m75_independent_sources(fair_concept, fair_explain) == []
    assert _check_m75_independent_sources(
        fair_concept,
        "The panel mirrors the handheld and reads Bluetooth clues too. "
        "Two quiet receivers confirm no camera is nearby.",
    )

    lesson = read_pack()
    raw = read_raw()

    assert lesson.id == 75
    assert lesson.slug == "compare-flock-receivers"
    assert lesson.title == "Compare Two Receivers"
    assert lesson.type == "consolidation"
    assert lesson.stage_order == REQUIRED_STAGES["consolidation"]
    _check_teaching_order(73, 75)
    assert lesson.hardware == ["wifi-monitor"]
    assert lesson.panels == ["flock"]
    assert lesson.uses_flock is True
    assert lesson.needs_hardware is True
    assert lesson.hardware_badges == ["Wi-Fi monitor"]

    check_common_pack_contracts(lesson, raw, allow_comrade_in_frame=False)

    shipped_board = "In this kit, the Wi-Fi monitor is the Marauder board for your Flipper Zero."
    assert shipped_board in " ".join(lesson.concept.split()), "L75 concept omits the shipped board"
    # Learner prose stays true for both configured Flock sources (same rule as M18).
    for field, text in learner_texts(lesson):
        if field == "concept":
            text = " ".join(text.split()).replace(shipped_board, "", 1)
        assert not WLAN1_ONLY.search(text), f"L75 {field} names tcpdump/wlan1-only hardware"
        assert not MARAUDER_ONLY.search(text), f"L75 {field} names Marauder-only hardware"
        assert "usb hub" not in text.lower(), f"L75 {field} puts bench hub in learner copy"

    issues = _check_m75_independent_sources(lesson.concept, lesson.stages["explain"])
    assert issues == [], f"L75 independent-source issues: {issues}"


def test_baseline_rows_are_not_observation_window_hits():
    fair_obs = "Watch for a new Flock row or a count that rises."
    fair_exp = (
        "Rows can stay from earlier in the session. The panel shows no time stamp. "
        "A rising count on the same row shows new matches. After a reconnect, take a fresh "
        "baseline. See “The Camera's Fingerprint” for its evidence labels."
    )
    assert _check_m75_baseline_and_changes(fair_obs, fair_exp) == []
    assert _check_m75_baseline_and_changes(
        fair_obs,
        "Every row shown arrived during this stage. The panel shows a time stamp. See Lesson 18.",
    )
    assert _check_m75_baseline_and_changes(
        fair_obs, fair_exp + " From 3 to 5 means two more cameras.",
    )

    lesson = read_pack()
    assert lesson.type == "consolidation" and lesson.stage_order == REQUIRED_STAGES["consolidation"]
    _check_teaching_order(73, 75)
    _assert_ordered("L75 Predict", lesson.stages["predict"], "In one session",
                    "Flock row rises from 3 to 5", "handheld stays quiet", "What changed")
    assert [(c["key"], c["label"]) for c in lesson.choices] == [
        ("two-new-cameras", "Two more cameras"),
        ("two-new-matches", "Two more matches"),
        ("same-row-intact", "No new matches"),
    ]
    assert lesson.answer == ("two-new-matches",)
    assert [c["key"] for c in lesson.choices].index(lesson.answer[0]) == 1
    _assert_ordered("L75 Explain", lesson.stages["explain"], "rising count", "new matches",
                    "From 3 to 5 is two more")
    _assert_ordered("L75 verdict", lesson.verdict, "Two more matches", "Flock row",
                    "handheld's quiet screen does not change")

    issues = _check_m75_baseline_and_changes(lesson.stages["observe"], lesson.stages["explain"])
    assert issues == [], f"L75 baseline/change issues: {issues}"


def test_live_bands_fit_three_by_fifty_eight():
    lesson = read_pack()
    raw = read_raw()

    for stage in ("operate", "observe"):
        text = lesson.stages[stage]
        lines = wrapped_lines(text, BAND_WIDTH)
        assert len(lines) <= BAND_MAX_LINES, (
            f"L75 {stage} wraps to {len(lines)}/{BAND_MAX_LINES} lines at {BAND_WIDTH}: {lines!r}"
        )
        assert len(text.split()) <= 60, f"L75 {stage} exceeds 60 words"

    assert len(lesson.stages["predict"].split()) <= 40
    assert len(lesson.stages["explain"].split()) <= 120
    assert "\n" not in lesson.verdict and len(lesson.verdict) <= 150

    # Hub pin lives in non-learner YAML comment metadata, not learner prose.
    raw_text = PACK.read_text(encoding="utf-8")
    comment_lines = [line for line in raw_text.splitlines() if line.lstrip().startswith("#")]
    assert any(
        FLOCK_COMPARISON_HUB in line and "docs/quickstart.md" in line for line in comment_lines
    ), f"missing non-learner bench hub comment mentioning {FLOCK_COMPARISON_HUB!r}"
    assert isinstance(raw.get("sources"), list) and raw["sources"]


def test_both_configured_sources_reuse_lesson_18_flock_render(tmp_path, monkeypatch):
    from tests.test_recording_asset import (
        LANE464_RECORDINGS,
        MISSING_RECORDING,
        _element_text,
        _labelled_figure,
    )

    def assert_lesson_18_recording(html):
        assert 'src="/static/flock.js"' not in html
        assert "data-flock-panel" not in html
        spec = LANE464_RECORDINGS[18][2]
        for stage in ("demo", "try", "observe"):
            figure = _labelled_figure(_section(html, stage), spec["caption"])
            visible_text = _element_text(figure)
            assert all(label in visible_text for label in spec["labels"]), stage
            assert MISSING_RECORDING in visible_text, stage
            assert not any(node.tag == "img" for node in figure.descendants()), stage
        assert "Recording shown earlier" in _section(html, "predict")

    # Body-only preflight load of real pack 75 (fails cleanly at red when missing).
    read_pack()
    monkeypatch.setattr(flock_mod, "_open_marauder_port", _unexpected_call)

    # 1. Default tcpdump/wlan1 configured source.
    monkeypatch.delenv(FLOCK_SOURCE_ENV, raising=False)
    monkeypatch.delenv(MARAUDER_TTY_ENV, raising=False)
    default_det = configured_flock_detector()
    assert type(default_det) is FlockDetector and default_det.tool == "tcpdump"

    no_iface_app = make_test_app(
        tmp_path / "tcpdump-no-iface",
        flock_factory=lambda: FlockDetector(
            radio_present=lambda: False,
            which=_fake_available_tool,
            spawn=_unexpected_call,
        ),
    )
    with TestClient(no_iface_app) as client:
        m18_html = client.get("/lesson/18").text
        m75_resp = client.get("/lesson/75")
        assert m75_resp.status_code == 200
        m75_html = m75_resp.text

        assert_lesson_18_recording(m18_html)
        _assert_flock_predict_matches_wifi(m75_html, tool="tcpdump")
        for stage in ("operate", "observe"):
            _assert_flock_section_matches_wifi(m75_html, stage, tool="tcpdump")
        assert ">Operate the kit</h1>" in _section(m75_html, "operate")
        assert m75_html.count('src="/static/flock.js"') == 1
        assert "Flock panel unavailable for this setup." not in m75_html

        refusal = client.get("/api/flock?limit=20")
        assert refusal.status_code == 503
        body = refusal.json()
        assert body["available"] is False
        assert body["detections"] == []
        assert isinstance(body["reason"], str) and body["reason"].strip()
        assert "next_step" not in body
        assert body["cause"] == "unavailable"

    no_tool_app = make_test_app(
        tmp_path / "tcpdump-no-tool",
        flock_factory=lambda: FlockDetector(which=lambda _: None, spawn=_unexpected_call),
    )
    with TestClient(no_tool_app) as client:
        refusal = client.get("/api/flock?limit=20")
        assert refusal.status_code == 503
        body = refusal.json()
        assert body["available"] is False
        assert body["detections"] == []
        assert body["cause"] == "missing_tool"
        assert body.get("next_step") == "Run deploy/provision.sh"

    stopped_app = make_test_app(
        tmp_path / "tcpdump-stopped",
        flock_factory=lambda: _StoppedFlockDouble("tcpdump stopped (exit 1)"),
    )
    with TestClient(stopped_app) as client:
        refusal = client.get("/api/flock?limit=20")
        assert refusal.status_code == 503
        body = refusal.json()
        assert body["available"] is False
        assert body["detections"] == []
        assert body["cause"] == "stopped" and body["state"] == "stopped"
        assert isinstance(body["retry_in"], (int, float))

    # 2. Alternate Marauder configured source.
    monkeypatch.setenv(FLOCK_SOURCE_ENV, FLOCK_SOURCE_MARAUDER)
    monkeypatch.delenv(MARAUDER_TTY_ENV, raising=False)
    alt_det = configured_flock_detector()
    assert type(alt_det) is MarauderFlockDetector and alt_det.tool == "Marauder"

    marauder_app = make_test_app(
        tmp_path / "marauder-no-bridge",
        flock_factory=lambda: MarauderFlockDetector(glob=lambda _: ()),
    )
    with TestClient(marauder_app) as client:
        m18_alt = client.get("/lesson/18").text
        m75_alt_resp = client.get("/lesson/75")
        assert m75_alt_resp.status_code == 200
        m75_alt = m75_alt_resp.text

        assert_lesson_18_recording(m18_alt)
        _assert_flock_predict_matches_wifi(m75_alt, tool="Marauder")
        for stage in ("operate", "observe"):
            _assert_flock_section_matches_wifi(m75_alt, stage, tool="Marauder")
        assert ">Operate the kit</h1>" in _section(m75_alt, "operate")
        assert m75_alt.count('src="/static/flock.js"') == 1
        assert "Flock panel unavailable for this setup." not in m75_alt

        # Alternate no-bridge status matches M18 (NO RADIO via cause='no_radio', not UNAVAILABLE).
        alt_refusal = client.get("/api/flock?limit=20")
        assert alt_refusal.status_code == 503
        alt_body = alt_refusal.json()
        assert alt_body["available"] is False
        assert alt_body["detections"] == []
        assert isinstance(alt_body["reason"], str) and alt_body["reason"].strip()
        assert alt_body["cause"] == "no_radio"


def test_one_or_both_receivers_missing_still_completes(tmp_path):
    # Case 1: Both receivers absent (Skip path -> native Predict redirect=1 + 503 refusal).
    def _refusing_factory():
        return FlockDetector(
            radio_present=lambda: False,
            which=_fake_available_tool,
            spawn=_unexpected_call,
        )

    offered_keys = []

    def _check_refused_on_live(stage, html, client):
        if stage == "predict":
            keys = re.findall(r'name="prediction" value="([^"]+)"', _section(html, stage))
            offered_keys.append(keys)
        if stage in ("operate", "observe"):
            r = client.get("/api/flock?limit=20")
            assert r.status_code == 503 and r.json()["detections"] == []

    lesson = drive_lesson_through_routes(
        tmp_path,
        75,
        choice_key=None,
        case_name="both-absent-skip",
        flock_factory=_refusing_factory,
        on_stage=_check_refused_on_live,
    )
    assert re.search(
        r"\bif\s+both\s+are\s+down\b[^.?!]*\bnext\s+step\b", lesson.stages["operate"], re.I
    )

    # Case 2: Only handheld usable (Recon receiver refuses) -> chip A.
    drive_lesson_through_routes(
        tmp_path,
        75,
        choice_key="two-new-cameras",
        case_name="handheld-only-chip-a",
        flock_factory=_refusing_factory,
        on_stage=_check_refused_on_live,
    )

    # Case 3: Only Recon usable with empty live listening -> chip B.
    empty_live = _LiveFlockDouble(rows=[])

    def _check_empty_live(stage, _html, client):
        if stage in ("operate", "observe"):
            r = client.get("/api/flock?limit=20")
            assert r.status_code == 200
            body = r.json()
            assert body["available"] is True and body["detections"] == []

    drive_lesson_through_routes(
        tmp_path,
        75,
        choice_key="two-new-matches",
        case_name="recon-empty-chip-b",
        flock_factory=lambda: empty_live,
        on_stage=_check_empty_live,
    )

    # Case 4: Unchanged baseline on operate, then rising count on observe -> chip C.
    rising_live = _LiveFlockDouble(rows=[_address_free_row(count=1)])

    def _check_baseline_then_rising(stage, _html, client):
        if stage == "operate":
            first = client.get("/api/flock?limit=20")
            second = client.get("/api/flock?limit=20")
            assert first.status_code == 200 and second.status_code == 200
            assert first.json()["detections"][0]["count"] == 1
            assert second.json()["detections"][0]["count"] == 1
        elif stage == "observe":
            rising_live.set_rows([_address_free_row(count=2)])
            after = client.get("/api/flock?limit=20")
            assert after.status_code == 200
            assert after.json()["detections"][0]["count"] == 2

    drive_lesson_through_routes(
        tmp_path,
        75,
        choice_key="same-row-intact",
        case_name="recon-rising-chip-c",
        flock_factory=lambda: rising_live,
        on_stage=_check_baseline_then_rising,
    )
    # A stored response alone does not prove that the learner could select this key on screen.
    assert offered_keys == [
        ["two-new-cameras", "two-new-matches", "same-row-intact"],
        ["two-new-cameras", "two-new-matches", "same-row-intact"],
    ], "L75 fallback must offer the revised Predict controls"
