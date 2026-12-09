# ABOUTME: Tests Wi-Fi survey parsing, read-only nmcli execution, /api/survey, and lesson 39.
# ABOUTME: Uses format-based nmcli fixtures (no live scan) and guards V1-V5 requirements.

from __future__ import annotations

import io
import json
import re
import shutil
import sqlite3
import subprocess
from contextlib import closing
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from sigint101 import childproc, storage
from sigint101 import survey as survey_mod
from sigint101.app import PACK_DIR, create_app
from sigint101.events import read_events
from sigint101.exam import POOL_PATH
from sigint101.hardware import RadioProbe
from sigint101.lessons import REQUIRED_STAGES, load_lesson_file, parse_lesson
from sigint101.migrations import migrate_store_copy, reviewed_signatures
from sigint101.progress import Progress
from sigint101.snapshot import GENERATION_MARKER_FILENAME
from sigint101.storage import schema_signature
from sigint101.survey import (
    CENSUS_FIELDS,
    DEVICE_COMMAND,
    ENVELOPE_FIELDS,
    RADIO_COMMAND,
    SURVEY_COMMAND,
    SurveyUnavailable,
    WifiNetwork,
    WifiSurvey,
    channel_census,
    parse_nmcli_line,
    parse_nmcli_wifi,
    split_nmcli_terse,
)
from sigint101.trial import TRIAL_READY_PATH, create_trial_app
from sigint101.units import teaching_position, unit_for_lesson

REPO_ROOT = Path(__file__).resolve().parent.parent
PACK_M39 = REPO_ROOT / "lesson_packs" / "39-wifi-survey.yaml"
FIXTURE_PACKS = Path(__file__).resolve().parent / "fixtures" / "lesson_packs"
DENSE_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "survey" / "dense_nmcli.txt"

# Format-based nmcli fixtures following nmcli(1) terse output (-t -f
# SSID,BSSID,CHAN,FREQ,SIGNAL,SECURITY dev wifi list --rescan no, default --escape yes: colons and
# backslashes inside fields are backslash-escaped, hidden networks carry an empty SSID). All BSSIDs
# use locally administered MAC addresses (02:...).
NMCLI_FIXTURE = "\n".join([
    r"CafeNet:02\:00\:00\:00\:ee\:01:1:2412 MHz:84:WPA2",
    r"Lab\:5G:02\:00\:00\:00\:ee\:02:36:5180 MHz:71:WPA2 WPA3",
    r"Ops\\West\:2:02\:00\:00\:00\:ee\:03:6:2437 MHz:63:WPA2",
    r":02\:00\:00\:00\:ee\:04:6:2437 MHz:55:WPA2",
    r"GuestOpen:02\:00\:00\:00\:ee\:05:6:2437 MHz:42:",
    r"LibraryFree:02\:00\:00\:00\:ee\:06:11:2462 MHz:39:--",
    r"--:02\:00\:00\:00\:ee\:07:11:2462 MHz:28:WPA2",
    r"SixGigAP:02\:00\:00\:00\:ee\:08:1:5955 MHz:77:WPA3",
])

NMCLI_DEVICES_READY = "wlan0:wifi:connected\nwlan1:wifi:unmanaged\neth0:ethernet:connected\n"


class _FakeScanChild:
    """In-memory child matching GroupPopen's surface so tests never spawn real nmcli."""

    def __init__(self, argv, *, stdout="", stderr="", returncode=0, timeout=False):
        self.args = list(argv)
        self._stdout = stdout
        self.returncode = None if timeout else returncode
        self._timeout = timeout
        self.stderr = io.StringIO(stderr)
        self.stdout = io.StringIO(stdout)
        self.terminated = False
        self.killed = False

    def poll(self):
        return self.returncode

    def communicate(self, timeout=None):
        self.seen_timeout = timeout
        if self._timeout:
            raise subprocess.TimeoutExpired(self.args, timeout)
        self.stdout.close()
        return self._stdout, None

    def terminate(self):
        self.terminated = True
        self.returncode = -15

    def kill(self):
        self.killed = True
        self.returncode = -9

    def wait(self, timeout=None):
        if self.returncode is None:
            self.returncode = -15
        return self.returncode


def _fake_nmcli_spawn(
    *,
    radio_out="enabled\n",
    devices_out=NMCLI_DEVICES_READY,
    list_out=NMCLI_FIXTURE,
    radio_rc=0,
    devices_rc=0,
    list_rc=0,
    radio_err="",
    devices_err="",
    list_err="",
    timeout_on=None,
    seen=None,
):
    """Fake spawn dispatching nmcli radio, device, and wifi list commands like real nmcli."""
    def spawn(argv):
        cmd = tuple(argv)
        if cmd == RADIO_COMMAND:
            child = _FakeScanChild(
                argv, stdout=radio_out, stderr=radio_err, returncode=radio_rc,
                timeout=(timeout_on == "radio"),
            )
        elif cmd == DEVICE_COMMAND:
            child = _FakeScanChild(
                argv, stdout=devices_out, stderr=devices_err, returncode=devices_rc,
                timeout=(timeout_on == "device"),
            )
        elif cmd == SURVEY_COMMAND:
            child = _FakeScanChild(
                argv, stdout=list_out, stderr=list_err, returncode=list_rc,
                timeout=(timeout_on == "list"),
            )
        else:
            raise AssertionError(f"unexpected nmcli argv: {argv!r}")
        if seen is not None:
            seen.append(child)
        return child

    return spawn


def _absent():
    return RadioProbe(False, "lsusb", "no RTL2832U on USB bus")


def _client(tmp_path, *, pack_dir=FIXTURE_PACKS, survey_factory=None):
    return TestClient(create_app(
        pack_dir=pack_dir,
        data_dir=tmp_path,
        probe=_absent,
        survey_factory=survey_factory,
    ))


# --- V3 & V4: nmcli command, terse parser, band + channel census -------------------------------


def test_command_is_read_only_terse_wifi_list_with_rescan_no_and_freq():
    assert RADIO_COMMAND == ("nmcli", "-t", "-f", "WIFI", "radio")
    assert DEVICE_COMMAND == ("nmcli", "-t", "-f", "DEVICE,TYPE,STATE", "device")
    assert SURVEY_COMMAND == (
        "nmcli", "-t", "-f", "SSID,BSSID,CHAN,FREQ,SIGNAL,SECURITY",
        "dev", "wifi", "list", "--rescan", "no",
    )
    assert "connect" not in SURVEY_COMMAND
    assert ENVELOPE_FIELDS == ("ssid", "bssid", "band", "channel", "freq_mhz", "signal", "security")
    assert CENSUS_FIELDS == ("band", "channel", "count", "hidden", "open", "strongest", "ssids")


def test_split_nmcli_terse_unescapes_colons_and_backslashes():
    line = r"Ops\\West\:2:02\:00\:00\:00\:ee\:03:6:2437 MHz:63:WPA2"
    assert split_nmcli_terse(line) == [
        r"Ops\West:2", "02:00:00:00:ee:03", "6", "2437 MHz", "63", "WPA2",
    ]


def test_parse_nmcli_line_handles_escaped_ssid_colons_band_hidden_and_open():
    colon_net = parse_nmcli_line(r"Lab\:5G:02\:00\:00\:00\:ee\:02:36:5180 MHz:71:WPA2 WPA3")
    assert colon_net == WifiNetwork(
        ssid="Lab:5G",
        bssid="02:00:00:00:EE:02",
        band="5 GHz",
        channel=36,
        freq_mhz=5180,
        signal=71,
        security="WPA2 WPA3",
    )

    six_net = parse_nmcli_line(r"SixGigAP:02\:00\:00\:00\:ee\:08:1:5955 MHz:77:WPA3")
    assert six_net is not None
    assert six_net.band == "6 GHz"
    assert six_net.channel == 1
    assert six_net.freq_mhz == 5955

    hidden = parse_nmcli_line(r":02\:00\:00\:00\:ee\:04:6:2437 MHz:55:WPA2")
    assert hidden is not None
    assert hidden.ssid is None
    assert hidden.bssid == "02:00:00:00:EE:04"
    assert hidden.band == "2.4 GHz"
    assert hidden.channel == 6

    dash_hidden = parse_nmcli_line(r"--:02\:00\:00\:00\:ee\:07:11:2462 MHz:28:WPA2")
    assert dash_hidden is not None
    assert dash_hidden.ssid is None

    open_empty = parse_nmcli_line(r"GuestOpen:02\:00\:00\:00\:ee\:05:6:2437 MHz:42:")
    open_dash = parse_nmcli_line(r"LibraryFree:02\:00\:00\:00\:ee\:06:11:2462 MHz:39:--")
    assert open_empty is not None and open_empty.security == "Open"
    assert open_dash is not None and open_dash.security == "Open"


@pytest.mark.parametrize("bad_line", [
    "",
    "   ",
    "too:few:fields",
    "too:many:fields:here:1:2:3",
    r"BadChan:02\:00\:00\:00\:ee\:01:notanint:2412 MHz:50:WPA2",
    r"ZeroChan:02\:00\:00\:00\:ee\:01:0:2412 MHz:50:WPA2",
    r"BadFreq:02\:00\:00\:00\:ee\:01:6:notafreq:50:WPA2",
    r"BadSig:02\:00\:00\:00\:ee\:01:6:2437 MHz:loud:WPA2",
    r"NoBssid::6:2437 MHz:50:WPA2",
    r"DashBssid:--:6:2437 MHz:50:WPA2",
])
def test_parse_nmcli_line_ignores_blank_or_malformed_lines(bad_line):
    assert parse_nmcli_line(bad_line) is None


def test_parse_nmcli_wifi_deduplicates_bssid_per_band_and_channel():
    raw = "\n".join([
        r"CafeNet:02\:00\:00\:00\:ee\:01:1:2412 MHz:40:WPA2",
        r"CafeNet:02\:00\:00\:00\:EE\:01:1:2412 MHz:82:WPA2",
        r"CafeNet6:02\:00\:00\:00\:EE\:01:1:5955 MHz:75:WPA3",
    ])
    nets = parse_nmcli_wifi(raw)
    assert len(nets) == 2
    by_band = {n.band: n for n in nets}
    assert by_band["2.4 GHz"].signal == 82
    assert by_band["6 GHz"].signal == 75


def test_channel_census_keys_by_band_and_channel_never_merging_6ghz_into_24ghz():
    nets = parse_nmcli_wifi(NMCLI_FIXTURE)
    assert len(nets) == 8
    census = channel_census(nets)
    assert [(row["band"], row["channel"]) for row in census] == [
        ("2.4 GHz", 1),
        ("2.4 GHz", 6),
        ("2.4 GHz", 11),
        ("5 GHz", 36),
        ("6 GHz", 1),
    ]

    ch1_24 = census[0]
    ch1_6 = census[4]
    assert ch1_24["ssids"] == ["CafeNet"] and ch1_24["count"] == 1
    assert ch1_6["ssids"] == ["SixGigAP"] and ch1_6["count"] == 1

    ch6 = census[1]
    assert ch6 == {
        "band": "2.4 GHz",
        "channel": 6,
        "count": 3,
        "hidden": 1,
        "open": 1,
        "strongest": 63,
        "ssids": ["GuestOpen", r"Ops\West:2"],
    }

    for net in nets:
        assert tuple(net.as_dict().keys()) == ENVELOPE_FIELDS
    for bucket in census:
        assert set(bucket.keys()) == set(CENSUS_FIELDS)
        for forbidden in ("payload", "data", "body", "content", "packet", "frame"):
            assert forbidden not in bucket


def test_dense_fixture_parses_many_networks_across_all_three_bands():
    nets = parse_nmcli_wifi(DENSE_FIXTURE.read_text(encoding="utf-8"))
    census = channel_census(nets)
    assert len(nets) >= 18
    assert len(census) >= 10
    bands = {row["band"] for row in census}
    assert bands == {"2.4 GHz", "5 GHz", "6 GHz"}
    # Both 2.4 GHz ch 1 and 6 GHz ch 1 appear as distinct rows; 2.4 GHz ch 1 has two 32-char SSIDs.
    ch1_24 = next(r for r in census if r["band"] == "2.4 GHz" and r["channel"] == 1)
    ch1_6 = next(r for r in census if r["band"] == "6 GHz" and r["channel"] == 1)
    assert ch1_24["count"] == 6 and ch1_24["hidden"] == 1 and ch1_24["open"] == 1
    assert any(len(s) == 32 for s in ch1_24["ssids"])
    assert ch1_6["ssids"] == ["SixGigCafe"]


# --- V2 & V3: WifiSurvey execution, radio-off / unmanaged refusal, and timeout -----------------


def test_wifi_survey_checks_radio_and_devices_then_runs_rescan_no_census():
    seen = []
    scanner = WifiSurvey(
        spawn=_fake_nmcli_spawn(seen=seen),
        which=lambda name: "/usr/bin/nmcli" if name == "nmcli" else None,
        radio_present=lambda: True,
        timeout=7.5,
    )
    result = scanner.scan()
    assert [tuple(c.args) for c in seen] == [RADIO_COMMAND, DEVICE_COMMAND, SURVEY_COMMAND]
    assert all(c.seen_timeout == 7.5 for c in seen)
    assert result["total"] == 8
    assert [(c["band"], c["channel"]) for c in result["channels"]] == [
        ("2.4 GHz", 1), ("2.4 GHz", 6), ("2.4 GHz", 11), ("5 GHz", 36), ("6 GHz", 1),
    ]
    assert result["command"] == (
        "nmcli -t -f SSID,BSSID,CHAN,FREQ,SIGNAL,SECURITY dev wifi list --rescan no"
    )
    assert result["cached"] is True
    assert "age_s" not in result
    assert all(tuple(n.keys()) == ENVELOPE_FIELDS for n in result["networks"])


def test_wifi_survey_reports_cached_without_invented_console_age():
    # F2: --rescan no reads NetworkManager's cache; without NetworkManager's real LastScan
    # timestamp, the survey reports cached=True and never invents a console-observed age_s.
    current_list = [NMCLI_FIXTURE]

    def dynamic_spawn(argv):
        cmd = tuple(argv)
        if cmd == RADIO_COMMAND:
            return _FakeScanChild(argv, stdout="enabled\n")
        if cmd == DEVICE_COMMAND:
            return _FakeScanChild(argv, stdout=NMCLI_DEVICES_READY)
        if cmd == SURVEY_COMMAND:
            return _FakeScanChild(argv, stdout=current_list[0])
        raise AssertionError(f"unexpected nmcli argv: {argv!r}")

    scanner = WifiSurvey(
        spawn=dynamic_spawn,
        which=lambda name: "/usr/bin/nmcli",
        radio_present=lambda: True,
    )
    first = scanner.scan()
    second = scanner.scan()
    current_list[0] = r"CafeNet:02\:00\:00\:00\:ee\:01:1:2412 MHz:90:WPA2"
    changed = scanner.scan()
    for snap in (first, second, changed):
        assert snap["cached"] is True
        assert "age_s" not in snap


def test_nmcli_popen_forces_lc_all_c_locale(monkeypatch):
    # F9: nmcli(1) localizes words like disabled/unmanaged/unavailable unless run with LC_ALL=C.
    import sys

    monkeypatch.setenv("LC_ALL", "fr_FR.UTF-8")
    captured = {}

    def fake_spawn(argv, **kwargs):
        captured["argv"] = list(argv)
        captured["kwargs"] = kwargs
        return _FakeScanChild(argv)

    monkeypatch.setattr(survey_mod, "spawn", fake_spawn)
    survey_mod._popen(list(RADIO_COMMAND))
    assert captured["argv"] == list(RADIO_COMMAND)
    assert captured["kwargs"]["env"]["LC_ALL"] == "C"

    # End-to-end proof through childproc.spawn: a real child inherits LC_ALL=C, not fr_FR.UTF-8.
    monkeypatch.setattr(survey_mod, "spawn", childproc.spawn)
    proc = survey_mod._popen([sys.executable, "-c", "import os; print(os.environ['LC_ALL'])"])
    out, _ = proc.communicate(timeout=5)
    assert proc.returncode == 0
    assert out.strip() == "C"


def test_wifi_survey_refuses_honestly_when_wifi_radio_is_off_even_though_list_exits_0():
    # Real nmcli behaviour: with Wi-Fi soft-blocked or off, `nmcli -t -f WIFI radio` prints
    # `disabled` and `dev wifi list` would print nothing and exit 0. We must refuse "Wi-Fi radio
    # is off" rather than reporting LIVE with 0 networks.
    seen = []
    scanner = WifiSurvey(
        spawn=_fake_nmcli_spawn(radio_out="disabled\n", list_out="", seen=seen),
        which=lambda name: "/usr/bin/nmcli",
        radio_present=lambda: True,
    )
    with pytest.raises(SurveyUnavailable, match="Wi-Fi radio is off"):
        scanner.scan()
    assert [tuple(c.args) for c in seen] == [RADIO_COMMAND]


@pytest.mark.parametrize("devices_out, complaint", [
    ("wlan0:wifi:unmanaged\neth0:ethernet:connected\n", "no managed Wi-Fi device"),
    ("eth0:ethernet:connected\nlo:loopback:connected (externally)\n", "no managed Wi-Fi device"),
    ("wlan0:wifi:unavailable\n", "unavailable"),
])
def test_wifi_survey_refuses_when_no_managed_wifi_device_is_available(devices_out, complaint):
    seen = []
    scanner = WifiSurvey(
        spawn=_fake_nmcli_spawn(devices_out=devices_out, list_out="", seen=seen),
        which=lambda name: "/usr/bin/nmcli",
        radio_present=lambda: True,
    )
    with pytest.raises(SurveyUnavailable, match=complaint):
        scanner.scan()
    assert [tuple(c.args) for c in seen] == [RADIO_COMMAND, DEVICE_COMMAND]


def test_wifi_survey_refuses_honestly_when_nmcli_is_missing():
    scanner = WifiSurvey(
        spawn=lambda argv: pytest.fail("must not spawn when nmcli is missing"),
        which=lambda name: None,
        radio_present=lambda: True,
    )
    with pytest.raises(SurveyUnavailable, match="nmcli is not installed"):
        scanner.scan()


def test_wifi_survey_refuses_honestly_when_no_wifi_radio_exists():
    scanner = WifiSurvey(
        spawn=lambda argv: pytest.fail("must not spawn when no Wi-Fi radio exists"),
        which=lambda name: "/usr/bin/nmcli",
        radio_present=lambda: False,
    )
    with pytest.raises(SurveyUnavailable, match="no Wi-Fi radio"):
        scanner.scan()


def test_wifi_survey_stops_timed_out_child_and_refuses(monkeypatch):
    monkeypatch.setattr(childproc, "STOP_WAIT_S", 0.01)
    children = []
    scanner = WifiSurvey(
        spawn=_fake_nmcli_spawn(timeout_on="list", seen=children),
        which=lambda name: "/usr/bin/nmcli",
        radio_present=lambda: True,
        timeout=2.0,
    )
    with pytest.raises(SurveyUnavailable, match="timed out"):
        scanner.scan()
    assert children[-1].terminated is True


def test_wifi_survey_reports_nonzero_exit_from_nmcli_honestly():
    crashed = WifiSurvey(
        spawn=_fake_nmcli_spawn(radio_rc=4, radio_err="Error: NetworkManager is not running.\n"),
        which=lambda name: "/usr/bin/nmcli",
        radio_present=lambda: True,
    )
    with pytest.raises(SurveyUnavailable, match="NetworkManager is not running"):
        crashed.scan()


# --- /api/survey route -------------------------------------------------------------------------


def test_api_survey_returns_census_with_envelope_fields_only(tmp_path):
    scanner = WifiSurvey(
        spawn=_fake_nmcli_spawn(),
        which=lambda name: "/usr/bin/nmcli",
        radio_present=lambda: True,
    )
    with _client(tmp_path, survey_factory=lambda: scanner) as client:
        resp = client.get("/api/survey")
    assert resp.status_code == 200
    body = resp.json()
    assert body["available"] is True
    assert body["cached"] is True
    assert "age_s" not in body
    assert body["total"] == 8
    assert body["command"] == (
        "nmcli -t -f SSID,BSSID,CHAN,FREQ,SIGNAL,SECURITY dev wifi list --rescan no"
    )
    assert [(c["band"], c["channel"]) for c in body["channels"]] == [
        ("2.4 GHz", 1), ("2.4 GHz", 6), ("2.4 GHz", 11), ("5 GHz", 36), ("6 GHz", 1),
    ]
    assert all(tuple(n.keys()) == ENVELOPE_FIELDS for n in body["networks"])
    assert "payload" not in json.dumps(body).lower()


@pytest.mark.parametrize("spawn_kwargs, expected_text", [
    ({"radio_out": "disabled\n", "list_out": ""}, "Wi-Fi radio is off"),
    ({"devices_out": "wlan0:wifi:unmanaged\n", "list_out": ""}, "no managed Wi-Fi device"),
    ({"devices_out": "wlan0:wifi:unavailable\n", "list_out": ""}, "unavailable"),
])
def test_api_survey_reports_radio_off_or_unmanaged_as_no_radio_503_not_live(
    tmp_path, spawn_kwargs, expected_text
):
    scanner = WifiSurvey(
        spawn=_fake_nmcli_spawn(**spawn_kwargs),
        which=lambda name: "/usr/bin/nmcli",
        radio_present=lambda: True,
    )
    with _client(tmp_path, survey_factory=lambda: scanner) as client:
        resp = client.get("/api/survey")
    assert resp.status_code == 503
    body = resp.json()
    assert body["available"] is False
    assert body["cause"] == "no_radio"
    assert expected_text in body["reason"]
    assert body["total"] == 0 and body["channels"] == []


def test_api_survey_reports_honest_no_radio_503_and_deduplicates_log(tmp_path):
    scanner = WifiSurvey(
        spawn=lambda argv: pytest.fail("must not run scan without a radio"),
        which=lambda name: "/usr/bin/nmcli",
        radio_present=lambda: False,
    )
    with _client(tmp_path, survey_factory=lambda: scanner) as client:
        first = client.get("/api/survey")
        second = client.get("/api/survey")
    assert first.status_code == 503
    assert second.status_code == 503
    body = first.json()
    assert body["available"] is False
    assert body["cause"] == "no_radio"
    assert "no Wi-Fi radio" in body["reason"]
    assert body["total"] == 0
    assert body["channels"] == []
    assert body["networks"] == []
    assert body["command"] is None
    blocked = [e for e in read_events(tmp_path / "events.jsonl") if e["kind"] == "survey_blocked"]
    assert len(blocked) == 1


def test_api_survey_reports_missing_nmcli_as_missing_tool(tmp_path):
    scanner = WifiSurvey(
        spawn=lambda argv: pytest.fail("must not spawn when nmcli missing"),
        which=lambda name: None,
        radio_present=lambda: True,
    )
    with _client(tmp_path, survey_factory=lambda: scanner) as client:
        resp = client.get("/api/survey")
    assert resp.status_code == 503
    body = resp.json()
    assert body["cause"] == "missing_tool"
    assert "nmcli is not installed" in body["reason"]


# A remedy a learner could paste or run: a package manager, an install verb, a script, sudo.
_INSTALL_COMMAND = re.compile(
    r"\b(?:sudo|apt(?:-get)?|dpkg|install(?:s|ing)?|enable|systemctl|raspi-config)\b"
    r"|\S+\.sh\b|^Run\b",
    re.I,
)


def test_missing_nmcli_remedy_names_networkmanager_and_gives_no_install_command(tmp_path):
    # F8: nmcli ships with NetworkManager, so it is missing only where NetworkManager does not run
    # the box's network (dhcpcd or ifupdown). Installing it there takes over every interface not
    # in /etc/network/interfaces, and a learner on Wi-Fi SSH could lose the link. provision.sh
    # does not install it either. So the remedy says why and leaves the switch to the bench.
    scanner = WifiSurvey(
        spawn=lambda argv: pytest.fail("must not spawn when nmcli missing"),
        which=lambda name: None,
        radio_present=lambda: True,
    )
    with _client(tmp_path, survey_factory=lambda: scanner) as client:
        body = client.get("/api/survey").json()
    step = body["next_step"]
    assert body["cause"] == "missing_tool"
    assert "NetworkManager" in step, step
    assert not _INSTALL_COMMAND.search(step), step


# --- Lesson loader + panel template + Lesson 39 intro pack --------------------------------------


def test_survey_panel_loads_and_cannot_combine_with_other_panels():
    base = {
        "id": 99,
        "slug": "survey-test",
        "title": "Survey Test",
        "concept": "c",
        "panels": ["survey"],
        "hardware": ["wifi"],
        "stages": {"predict": "p", "operate": "o", "observe": "b", "explain": "e"},
    }
    lesson = parse_lesson(base)
    assert lesson.uses_survey is True
    assert lesson.needs_hardware is True
    assert lesson.hardware_badges == []
    with pytest.raises(ValueError, match="survey"):
        parse_lesson({**base, "panels": ["survey", "gain"]})
    with pytest.raises(ValueError, match="survey"):
        parse_lesson({**base, "panels": ["survey", "flock"]})


def test_m39_pack_is_a_valid_unit_5_intro_lesson_with_survey_panel():
    lesson = load_lesson_file(PACK_M39)
    assert lesson.id == 39
    assert lesson.type == "intro"
    assert lesson.stage_order == ("frame", "demo", "try", "predict", "observe", "explain")
    for stage in REQUIRED_STAGES["intro"]:
        assert lesson.stages.get(stage, "").strip(), stage
    assert lesson.panels == ["survey"]
    assert lesson.uses_survey is True
    assert lesson.needs_hardware is True
    assert lesson.requires_tx is False
    assert lesson.tune is None
    assert lesson.predict_kind == "instrument"
    assert lesson.reveal_label == "What the radio does"
    assert unit_for_lesson(39).id == 5
    assert teaching_position(39) < teaching_position(18)


def test_m39_renders_predict_then_survey_panel_without_payload_field(tmp_path):
    scanner = WifiSurvey(
        spawn=_fake_nmcli_spawn(),
        which=lambda name: "/usr/bin/nmcli",
        radio_present=lambda: True,
    )
    with _client(tmp_path, pack_dir=PACK_M39.parent, survey_factory=lambda: scanner) as client:
        unit_html = client.get("/unit/5").text
        assert 'href="/lesson/39"' in unit_html
        assert re.search(rf'tile__code">\s*L{teaching_position(39)}\s*<', unit_html)

        first = client.get("/lesson/39").text
        assert "CENSUS HIDDEN" in first
        assert "waterfall-wrap--frozen" not in first
        assert 'data-stage="operate"' not in first
        # Post-predict stages render hidden on first load so the learner can step on without block.
        assert 'data-stage="observe" hidden' in first
        assert 'data-stage="explain" hidden' in first
        assert "data-survey-panel" in first
        assert "data-survey-payload" not in first
        assert "A network is open when it has no password" in first
        assert _M39_STEM in unescape(first)
        assert "How crowded the air is" in first

        commit = client.post(
            "/api/predict?lesson_id=39",
            data={"prediction": _M39_ANSWER},
            follow_redirects=False,
        )
        assert commit.status_code == 303

        open_html = client.get("/lesson/39").text
        assert "data-survey-panel" in open_html
        assert "data-survey-list" in open_html
        assert "data-survey-empty" in open_html
        assert 'src="/static/survey.js"' in open_html
        assert 'class="waterfall"' not in open_html
        assert "data-survey-payload" not in open_html
        assert "How crowded the air is" in open_html
        assert client.app.state.progress.get_correct(39) is True
        census = client.get("/api/survey")
        assert census.status_code == 200
        data = census.json()
        assert data["cached"] is True
        assert data["channels"] and all(set(row) == set(CENSUS_FIELDS) for row in data["channels"])
        assert "payload" not in json.dumps(data).lower()


# --- Technical census copy, not legal instruction --------------------------------------------

# Wi-Fi payload is still carried by radio even though this panel never reads or shows it.
_BARE_NOT_RADIO = re.compile(
    r"\b(?:not|isn['’]t|aren['’]t|never)\s+(?:an?\s+)?radio\b(?!\s*-|\s+communications?\b)",
    re.I,
)


# The scored chip scopes the panel to metadata; it must not say reading metadata is lawful,
# which Joffe never decided.
_LAWFUL_CLAIM = re.compile(
    r"\b(?:lawful|legal(?:ly)?|allowed|permitted|permissible|authori[sz]ed|fair\s+game|ok(?:ay)?)\b",
    re.I,
)
_CASE_COURT_OR_STATUTE = re.compile(
    r"\b(?:joffe|v\.\s+google|circuit|court|2510|2511|wiretap|statute|usc|held|ruled)\b"
    r"|\b(?:cir|u\.s\.c)\.",
    re.I,
)


def test_m39_scores_metadata_only_without_quizzing_the_law():
    lesson = load_lesson_file(PACK_M39)
    labels = {c["key"]: c["label"] for c in lesson.choices}
    assert tuple(c["key"] for c in lesson.choices) == _M39_KEYS
    assert lesson.answer == (_M39_ANSWER,)
    scored = labels[_M39_ANSWER]
    assert scored == "How crowded the air is"
    assert not _LAWFUL_CLAIM.search(scored), scored
    for key, label in labels.items():
        if key != _M39_ANSWER:
            assert not re.search(r"\bmetadata\s+only\b", label, re.I), label
    for text in (lesson.stages.get("predict", ""), *labels.values(), lesson.verdict):
        assert not _CASE_COURT_OR_STATUTE.search(text), text


def test_m39_intro_screens_teach_one_cached_census_row():
    lesson = load_lesson_file(PACK_M39)
    for stage in ("frame", "demo", "try"):
        text = lesson.stages.get(stage, "").strip()
        assert not _CASE_COURT_OR_STATUTE.search(text), (stage, text)
        assert not re.match(r"tonight\b", text, re.I), (stage, text)
        assert "☭" not in text, (stage, text)

    demo = lesson.stages.get("demo", "")
    for word in ("row", "band", "channel", "ssids?", "open", "signal", "cached"):
        assert re.search(rf"\b{word}\b", demo, re.I), f"demo must name {word}: {demo!r}"
    try_text = lesson.stages.get("try", "")
    assert re.search(r"\brow\b", try_text, re.I), try_text


def test_m39_copy_describes_the_rendered_census_columns():
    lesson = load_lesson_file(PACK_M39)
    issues = _m39_census_copy_issues(lesson.stages, lesson.verdict)
    assert not issues, "\n".join(issues)


_M39_STEM = (
    "One row reads: channel 6, 3 access points, 1 open. Which of these can that row tell you? "
    "Lock it in."
)
_M39_KEYS = ("letters", "crowding", "joiners")
_M39_ANSWER = "crowding"
_M39_OLD_CHOICES = (
    ("everything", "Yes, open traffic shows too"),
    ("envelope-only", "No, metadata only"),
    ("nothing", "Only once you join it"),
)
_M39_OLD_ANSWER = "envelope-only"
_M39_OLD_KEYS = tuple(key for key, _ in _M39_OLD_CHOICES)
_M39_SECTIONS = re.compile(r'<section\b(?P<attrs>[^>]*)>(?P<body>.*?)</section>', re.S)


def _m39_sections(html):
    return {
        stage[1]: (section["attrs"], section["body"])
        for section in _M39_SECTIONS.finditer(html)
        if (stage := re.search(r'\bdata-stage="([^"]+)"', section["attrs"]))
    }


class _SurveyScreenText(HTMLParser):
    """Read a stage as the active screen, ignoring hidden children and the answer chips."""

    _void = set("area base br col embed hr img input link meta param source track wbr".split())
    _targets = {"tune__caption", "decoder__axis"}

    def __init__(self, body):
        super().__init__()
        self.nodes = []
        self.labels = {}
        self._stack = []
        self.feed(body)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = set((attrs.get("class") or "").split())
        omit = (
            "hidden" in attrs or bool(classes & {"sr-only", "predict-chips"})
            or tag in {"script", "style", "template"}
        )
        if tag not in self._void:
            self._stack.append((tag, omit, classes & self._targets))

    def handle_endtag(self, tag):
        for index in range(len(self._stack) - 1, -1, -1):
            if self._stack[index][0] == tag:
                del self._stack[index:]
                break

    def handle_data(self, data):
        if any(omit for _, omit, _ in self._stack):
            return
        self.nodes.append(data)
        for _, _, targets in self._stack:
            for target in targets:
                self.labels.setdefault(target, []).append(data)


def test_m39_pre_predict_panel_captions_do_not_give_away_the_call(tmp_path):
    with _client(tmp_path, pack_dir=PACK_DIR) as client:
        response = client.get("/lesson/39")
    assert response.status_code == 200
    sections = _m39_sections(response.text)
    expected = {
        "demo": ("tune__caption", "Wi-Fi · cached channel list"),
        "try": ("tune__caption", "Wi-Fi · cached channel list"),
        "predict": ("decoder__axis", "nmcli · Wi-Fi survey"),
    }
    issues = []
    for stage in ("frame", "demo", "try", "predict"):
        _, markup = sections.get(stage, ("", ""))
        screen = _SurveyScreenText(markup)
        visible = " ".join(text.strip() for text in screen.nodes if text.strip())
        assert visible, f"{stage} has no screen text"
        if leaked := re.findall(r"\b(?:metadata|payload)\b", visible, re.I):
            issues.append(f"{stage} gives away {leaked!r}")
        if stage in expected:
            target, caption = expected[stage]
            actual = " ".join("".join(screen.labels.get(target, [])).split())
            if actual != caption:
                issues.append(f"{stage} .{target}: expected {caption!r}, got {actual!r}")
    assert not issues, "\n".join(issues)


_CENSUS_AP = r"(?:access[ -]points?|APs?)"
_CENSUS_PAIR = r"(?:band\s*(?:and|&|/)\s*channel|channel\s+within\s+(?:a|the|each)\s+band)"
_CENSUS_ROW_GROUP = (
    rf"\b(?:one|a|each|every)\s+row\b[^.!?]*?\b(?:per|for|covers?|represents?)\s+"
    rf"(?:(?:a|one|each|every|the)\s+)?{_CENSUS_PAIR}\b"
    rf"|\b(?:each|every)\s+{_CENSUS_PAIR}\b[^.!?]*?\b(?:one|a)\s+row\b"
)
_CENSUS_NAMES = r"(?:names?|SSIDs?)"
_CENSUS_COUNTS = r"(?:counts?|totals?|numbers?)"
_CENSUS_HIDDEN_OPEN = (
    rf"\b(?:hidden\s*(?:and|or|/|&)\s*open|open\s*(?:and|or|/|&)\s*hidden)"
    rf"\s+{_CENSUS_COUNTS}\b"
    rf"|\bhidden\s+{_CENSUS_COUNTS}\s*(?:,|and|or|/)\s*(?:and\s+)?open\s+{_CENSUS_COUNTS}\b"
    rf"|\b{_CENSUS_COUNTS}\s+(?:(?:of|for)\s+)?"
    r"(?:hidden\s+(?:and|or)\s+open|open\s+(?:and|or)\s+hidden)\b"
)
_CENSUS_AP_COUNT = (
    rf"\b{_CENSUS_AP}(?:\s+\(APs?\))?\s+{_CENSUS_COUNTS}\b"
    rf"|\b(?:how\s+many|(?:the\s+)?{_CENSUS_COUNTS}\s+of)\s+{_CENSUS_AP}\b"
)
_CENSUS_COLUMNS = (
    rf"\b{_CENSUS_PAIR}\b", rf"\b{_CENSUS_NAMES}\b", _CENSUS_HIDDEN_OPEN,
    _CENSUS_AP_COUNT, r"\b(?:strongest|highest)\s+signal\b",
)


def _m39_census_copy_issues(stages, verdict):
    issues = []
    frame, demo, practice = (stages.get(stage, "") for stage in ("frame", "demo", "try"))
    if not re.search(rf"\b{_CENSUS_AP}\b", frame, re.I) or not re.search(
        _CENSUS_ROW_GROUP, frame, re.I
    ):
        issues.append("frame must name access points and one row per band and channel")
    if re.search(
        r"\bannounce\s+themselves\b|\b(?:ten|10)\s+(?:times|beacons?)\s+(?:a|per)\s+second\b"
        r"|\b(?:ten|10)\s*hz\b|\bevery\s+100\s*(?:ms|milliseconds?)\b",
        frame, re.I,
    ):
        issues.append("frame must not claim a beacon rate")
    if not re.search(
        rf"\b(?:up to|at most|no more than)\s+(?:two|2)\s+(?:visible\s+)?{_CENSUS_NAMES}\b"
        rf"|\b(?:two|2)\s+{_CENSUS_NAMES}\s+(?:at most|maximum|max)\b",
        demo, re.I,
    ):
        issues.append("demo must state the two-name cap")
    if re.search(r"\b(?:from\s+)?left[\s-]+to[\s-]+right\b", practice, re.I):
        issues.append("try must not say left to right")
    question = re.search(r"[^.!?]+\?\s*$", practice)
    if not question or not (
        re.search(rf"\b{_CENSUS_AP}\b", question[0], re.I)
        and re.search(r"\bopen\b", question[0], re.I)
    ):
        issues.append("try must end by asking whether any access points are open")
    walkthrough = practice[:question.start()] if question else practice
    for stage, copy in (("demo", demo), ("try", walkthrough)):
        columns = [re.search(pattern, copy, re.I) for pattern in _CENSUS_COLUMNS]
        if not all(columns) or any(a.end() > b.start() for a, b in zip(columns, columns[1:])):
            issues.append(f"{stage} must follow the row's band/channel, names and counts, "
                          "AP count, strongest signal order")
    if not verdict.startswith("How crowded the air is:"):
        issues.append("verdict must answer how crowded the air is")
    if not re.search(
        rf"\b(?:a|each|one|every)\s+row\s+(?:counts?|tallies?|totals?)\s+"
        rf"(?:the\s+)?{_CENSUS_AP}\s+(?:for|on|per|by)\s+(?:(?:one|a|each|the)\s+)?{_CENSUS_PAIR}\b",
        verdict, re.I,
    ):
        issues.append("verdict must say that a row counts access points for one band and channel")
    if not re.search(
        r"\b(?:never|does not|doesn['’]t|cannot|can['’]t)\s+"
        r"(?:shows?|displays?|reveals?|includes?)\b"
        r"[^.!?]*\b(?:what\s+(?:people|users|devices)\s+send|payload|transmitted\s+content)\b",
        verdict, re.I,
    ):
        issues.append("verdict must say the census does not show what people send")
    return issues


@pytest.fixture
def m39_consolidation_packs(tmp_path):
    pack_dir = tmp_path / "consolidation-packs"
    shutil.copytree(PACK_DIR, pack_dir)
    path = pack_dir / PACK_M39.name
    pack = yaml.safe_load(path.read_text(encoding="utf-8"))
    # The saved rows came from the consolidation layout, not an intro with a renamed stage.
    stages = pack["stages"]
    pack.update(type="consolidation", predict_kind="knowledge",
                choices=[{"key": key, "label": label} for key, label in _M39_OLD_CHOICES],
                answer=[_M39_OLD_ANSWER],
                verdict="No, metadata only. A row counts access points for one band and channel "
                        "and never shows what people send.", stages={
        "predict": (
            'An open Wi-Fi network has no encryption. Under Joffe v. Google (9th Cir.), does '
            'that make its payload exempt "radio" — and where does this panel stop? Lock it in.'
        ),
        "operate": (
            "Read NetworkManager's cached Wi-Fi list (--rescan no): band, channel, SSID, BSSID, "
            "signal and security. No scan request, no connection, and no payload column."
        ),
        "observe": stages["observe"],
        "explain": stages["explain"],
    })
    path.write_text(yaml.safe_dump(pack, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return pack_dir


def _m39_generation(root):
    generation = root / "gen1"
    generation.mkdir(parents=True)
    for store in ("progress", "exam"):
        migrate_store_copy(
            root / f"missing-{store}.db", generation / f"{store}.db", store=store,
            allow_missing_source=True, scratch_dir=root / f"scratch-{store}",
        )
    (generation / GENERATION_MARKER_FILENAME).write_text(
        json.dumps({"generation_id": generation.name}) + "\n", encoding="utf-8"
    )
    return generation


def _m39_managed(generation, pack_dir=PACK_DIR):
    return TestClient(create_app(
        pack_dir=pack_dir, data_dir=generation, managed=True,
        probe=_absent, list_devices=lambda: [],
    ))


def _m39_sql(generation, query):
    db = generation / "progress.db"
    with closing(sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)) as conn:
        return conn.execute(query).fetchall()


def _m39_stages(generation):
    return _m39_sql(generation, "SELECT lesson_id, stage, furthest FROM stages ORDER BY lesson_id")


def _m39_responses(generation):
    return _m39_sql(
        generation, "SELECT lesson_id, kind, body, correct, updated FROM responses ORDER BY 1, 2"
    )


def _m39_trial(generation, pack_dir=PACK_DIR):
    trial = create_trial_app(
        pack_dir=pack_dir, data_dir=generation, pool_path=POOL_PATH, release_root=REPO_ROOT,
        require_release_manifest=False, probe=_absent,
    )
    with TestClient(trial) as client:
        return client.get(TRIAL_READY_PATH)


def _m39_ready(generation, pack_dir=PACK_DIR, *, retired=()):
    queries = ("SELECT * FROM stages ORDER BY lesson_id", "SELECT * FROM responses ORDER BY 1, 2",
               "SELECT name, CAST(value AS BLOB), updated FROM places ORDER BY name")
    before = [_m39_sql(generation, query) for query in queries]
    response = _m39_trial(generation, pack_dir)
    assert [_m39_sql(generation, query) for query in queries] == before
    body = response.json()
    assert body["retired"] == list(retired)
    assert response.status_code == 200, body["errors"]
    assert body["ready"] is True
    assert body["errors"] == []


def _m39_resume(client, stage, reached, *, exposed, committed=False):
    page = client.get("/lesson/39")
    assert page.status_code == 200
    sections = _m39_sections(page.text)
    shown = [name for name, (attrs, _) in sections.items() if not re.search(r"\shidden\b", attrs)]
    assert shown == [stage]
    assert f'data-reached="{reached}"' in page.text
    assert f'data-prediction-committed="{int(committed)}"' in page.text
    assert f'data-reveal-exposed="{int(exposed)}"' in page.text
    return page.text


def _m39_saved(client, generation, stage, furthest):
    assert _m39_stages(generation) == [(39, stage, furthest)]
    assert client.app.state.progress.get_stage(39) == {"stage": stage, "furthest": furthest}


def _m39_step(client, stage, *, furthest=None, exposed=None):
    response = client.post("/api/stage?lesson_id=39", data={"stage": stage})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["recorded"] is True
    assert body["stage"] == stage
    if furthest is not None:
        assert body["furthest"] == furthest
    if exposed is not None:
        assert body["reveal_exposed"] is exposed


def _m39_skip(client):
    response = client.post(
        "/api/stage?lesson_id=39&redirect=1", data={"stage": "operate"}, follow_redirects=False,
    )
    assert response.status_code == 303, response.text


def _m39_call(client, generation, key, *, after_reveal=False, revised=False):
    log = generation / "events.jsonl"
    before = read_events(log)
    response = client.post(
        "/api/predict?lesson_id=39", data={"prediction": key}, follow_redirects=False,
    )
    assert response.status_code == 303, response.text
    assert "cookie" not in response.request.headers
    events = [event["payload"] for event in read_events(log)[len(before):]
              if event["kind"] == "prediction"]
    assert len(events) == 1, events
    assert events[0]["lesson"] == 39
    assert events[0]["correct"] is (key in (_M39_OLD_ANSWER, _M39_ANSWER))
    assert events[0]["after_reveal"] is after_reveal
    assert events[0]["revised"] is revised


def _m39_retired(*keys):
    return tuple({"lesson_id": 39, "kind": "prediction", "key": key} for key in keys)


def _m39_archived_rows(client):
    return [tuple(row[field] for field in ("lesson_id", "kind", "body", "correct", "updated"))
            for row in client.app.state.progress.retired_answers() if row["lesson_id"] == 39]


@pytest.mark.parametrize("key", _M39_OLD_KEYS)
def test_m39_upgrade_resumes_after_an_old_prediction(tmp_path, m39_consolidation_packs, key):
    generation = _m39_generation(tmp_path)
    correct = key == _M39_OLD_ANSWER
    with _m39_managed(generation, m39_consolidation_packs) as old:
        _m39_call(old, generation, key)
        _m39_saved(old, generation, "operate", 1)
        assert old.app.state.progress.get_correct(39) is correct
    before = _m39_responses(generation)
    assert [row[:4] for row in before] == [(39, "prediction", key, int(correct))]

    # A pack that still offers Operate must not begin the upgrade.
    _m39_ready(generation, m39_consolidation_packs)
    with _m39_managed(generation, m39_consolidation_packs) as old:
        _m39_saved(old, generation, "operate", 1)

    _m39_ready(generation, retired=_m39_retired(key))
    with _m39_managed(generation) as intro:
        _m39_saved(intro, generation, "observe", 4)
        assert _m39_responses(generation) == []
        assert _m39_archived_rows(intro) == before
        assert intro.app.state.progress.get_correct(39) is None
        assert 'data-stage="frame" hidden' in _m39_resume(
            intro, "observe", 4, exposed=True, committed=False
        )
        db = generation / "progress.db"
        with closing(sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)) as conn:
            assert conn.execute("PRAGMA user_version").fetchone()[0] == 1
            assert schema_signature(conn) == reviewed_signatures("progress")["v1"]
    with _m39_managed(generation) as restarted:
        _m39_saved(restarted, generation, "observe", 4)
        _m39_resume(restarted, "observe", 4, exposed=True, committed=False)
        assert _m39_responses(generation) == []
        assert _m39_archived_rows(restarted) == before
    _m39_ready(generation)
    assert _m39_stages(generation) == [(39, "observe", 4)]


def test_m39_upgrade_preserves_reveal_history_and_classifies_revision(
    tmp_path, m39_consolidation_packs
):
    generation = _m39_generation(tmp_path)
    with _m39_managed(generation, m39_consolidation_packs) as old:
        _m39_call(old, generation, _M39_OLD_ANSWER)
        for stage in ("observe", "explain", "observe", "operate"):
            _m39_step(old, stage)
        _m39_saved(old, generation, "operate", 3)
    first_call = _m39_responses(generation)

    _m39_ready(generation, retired=_m39_retired(_M39_OLD_ANSWER))
    with _m39_managed(generation) as intro:
        _m39_saved(intro, generation, "observe", 5)
        html = _m39_resume(intro, "observe", 5, exposed=True, committed=False)
        assert re.search(r'<li class="rail-pip rail-pip--done" data-stage="explain"', html)
        _m39_step(intro, "predict", furthest=5, exposed=True)
        _m39_saved(intro, generation, "predict", 5)
        _m39_resume(intro, "predict", 5, exposed=True, committed=False)

        _m39_call(intro, generation, _M39_ANSWER, after_reveal=True, revised=False)
        _m39_call(intro, generation, "joiners", after_reveal=True, revised=True)
        late, = _m39_responses(generation)
        assert _m39_archived_rows(intro) == first_call
        assert late[:4] == (39, "prediction_after_reveal", "joiners", 0)
        assert intro.app.state.progress.get_correct(39) is None


@pytest.mark.parametrize(("walk", "old_pair", "new_pair"), [
    pytest.param(("predict",), ("predict", 1), ("predict", 4), id="predict-after-operate"),
    pytest.param(("observe", "operate", "predict"), ("predict", 2), ("predict", 4),
                 id="predict-after-observe"),
    pytest.param(("observe", "explain", "observe", "operate", "predict"),
                 ("predict", 3), ("predict", 5), id="predict-after-explain"),
    pytest.param(("observe",), ("observe", 2), ("observe", 4), id="observe-before-explain"),
    pytest.param(("observe", "explain", "observe"), ("observe", 3), ("observe", 5),
                 id="observe-after-explain"),
    pytest.param(("observe", "explain"), ("explain", 3), ("explain", 5), id="explain"),
])
def test_m39_upgrade_keeps_skipped_calls_late(
    tmp_path, m39_consolidation_packs, walk, old_pair, new_pair
):
    generation = _m39_generation(tmp_path)
    with _m39_managed(generation, m39_consolidation_packs) as old:
        _m39_skip(old)
        for stage in walk:
            _m39_step(old, stage)
        _m39_saved(old, generation, *old_pair)
        _m39_resume(old, *old_pair, exposed=True)
    assert _m39_responses(generation) == []

    _m39_ready(generation)
    with _m39_managed(generation) as intro:
        _m39_saved(intro, generation, *new_pair)
        _m39_resume(intro, *new_pair, exposed=True)
        stage, reached = new_pair
        for prev in {"explain": ("observe", "predict"), "observe": ("predict",), "predict": ()}[
            stage
        ]:
            _m39_step(intro, prev, furthest=reached, exposed=True)
            _m39_saved(intro, generation, prev, reached)
        _m39_resume(intro, "predict", reached, exposed=True)
        assert _m39_responses(generation) == []
        _m39_call(intro, generation, _M39_ANSWER, after_reveal=True)
        assert [row[:4] for row in _m39_responses(generation)] == [
            (39, "prediction_after_reveal", _M39_ANSWER, 1)
        ]
        assert intro.app.state.progress.get_prediction(39) is None
        assert intro.app.state.progress.get_correct(39) is None


def test_m39_upgrade_and_restart_keep_unexposed_predictions_fresh(
    tmp_path, m39_consolidation_packs
):
    # The intro first opens an empty old store; its later (Predict, 3) is not legacy history.
    native = _m39_generation(tmp_path / "native")
    with _m39_managed(native, m39_consolidation_packs):
        assert _m39_stages(native) == []
    with _m39_managed(native) as intro:
        _m39_resume(intro, "frame", 0, exposed=False)
        for stage in ("demo", "try", "predict"):
            _m39_step(intro, stage)
        _m39_saved(intro, native, "predict", 3)
        _m39_resume(intro, "predict", 3, exposed=False)
    _m39_ready(native)
    with _m39_managed(native) as restarted:
        _m39_assert_first_call_is_fresh(restarted, native)

    legacy = _m39_generation(tmp_path / "legacy")
    with _m39_managed(legacy, m39_consolidation_packs) as old:
        _m39_step(old, "predict", furthest=0, exposed=False)
        _m39_saved(old, legacy, "predict", 0)
        _m39_resume(old, "predict", 0, exposed=False)
    _m39_ready(legacy)
    with _m39_managed(legacy) as intro:
        _m39_saved(intro, legacy, "predict", 3)
        _m39_resume(intro, "predict", 3, exposed=False)

    with _m39_managed(legacy) as restarted:
        _m39_assert_first_call_is_fresh(restarted, legacy)


def _m39_assert_first_call_is_fresh(client, generation):
    _m39_saved(client, generation, "predict", 3)
    _m39_resume(client, "predict", 3, exposed=False)
    assert _m39_responses(generation) == []
    _m39_call(client, generation, _M39_ANSWER)
    assert [row[:4] for row in _m39_responses(generation)] == [
        (39, "prediction", _M39_ANSWER, 1)
    ]


def _m39_save_old_exposure(generation, pack_dir):
    with _m39_managed(generation, pack_dir) as old:
        _m39_skip(old)
        for stage in ("observe", "explain", "observe", "operate"):
            _m39_step(old, stage)
        _m39_saved(old, generation, "operate", 3)


def _m39_startup_disk_full(generation, monkeypatch):
    open_store = storage.open_managed_sqlite
    faults = []
    connections = []

    def open_full_store(path, **kwargs):
        conn = open_store(path, **kwargs)
        if Path(path) == generation / "progress.db" and not kwargs.get("read_only", False):
            limit = conn.execute("PRAGMA max_page_count").fetchone()[0]
            used = conn.execute("PRAGMA page_count").fetchone()[0]
            page_size = conn.execute("PRAGMA page_size").fetchone()[0]
            conn.execute(f"PRAGMA max_page_count={used}")
            conn.create_function("m39_disk_fault", 0, lambda: faults.append("SQLITE_FULL"))
            # Force a real SQLITE_FULL inside the stage write, with no change to the v1 schema.
            for action in ("UPDATE", "INSERT"):
                conn.execute(f"""
                    CREATE TEMP TRIGGER m39_full_{action} AFTER {action} ON main.stages
                    WHEN NEW.lesson_id=39 BEGIN
                        SELECT m39_disk_fault();
                        INSERT INTO places (name, value)
                        VALUES ('test-disk-full', zeroblob({(used + 1) * page_size}));
                    END
                """)
            connections.append((conn, limit))
        return conn

    monkeypatch.setattr(storage, "open_managed_sqlite", open_full_store)

    def restore_space():
        assert faults == ["SQLITE_FULL"], "startup must attempt the translation once"

        [(conn, limit)] = connections
        assert not conn.in_transaction, "startup must roll back the failed translation"
        for action in ("UPDATE", "INSERT"):
            conn.execute(f"DROP TRIGGER m39_full_{action}")
        conn.execute(f"PRAGMA max_page_count={limit}")
        monkeypatch.setattr(storage, "open_managed_sqlite", open_store)

    return restore_space


def test_m39_upgrade_retries_after_startup_disk_full(
    tmp_path, m39_consolidation_packs, monkeypatch
):
    generation = _m39_generation(tmp_path)
    _m39_save_old_exposure(generation, m39_consolidation_packs)
    before_stages = _m39_sql(generation, "SELECT * FROM stages")
    before_places = _m39_sql(generation, "SELECT * FROM places ORDER BY name")
    restore_space = _m39_startup_disk_full(generation, monkeypatch)
    with _m39_managed(generation) as intro:
        assert _m39_sql(generation, "SELECT * FROM stages") == before_stages
        assert _m39_sql(generation, "SELECT * FROM places ORDER BY name") == before_places
        assert _m39_responses(generation) == []
        _m39_resume(intro, "observe", 5, exposed=True)
        restore_space()

        _m39_step(intro, "predict", furthest=5, exposed=True)
        _m39_saved(intro, generation, "predict", 5)
        _m39_resume(intro, "predict", 5, exposed=True)
        _m39_call(intro, generation, _M39_ANSWER, after_reveal=True)
        assert [row[:4] for row in _m39_responses(generation)] == [
            (39, "prediction_after_reveal", _M39_ANSWER, 1)
        ]


def _m39_archived_bytes(generation):
    return _m39_sql(generation,
                    "SELECT name, CAST(value AS BLOB), updated FROM places "
                    "WHERE name GLOB '__retired_answer__:*' ORDER BY name")


def test_m39_upgrade_retries_on_prediction_after_startup_disk_full(
    tmp_path, m39_consolidation_packs, monkeypatch, caplog
):
    generation = _m39_generation(tmp_path)
    with closing(Progress(generation / "progress.db", managed=True)) as progress:
        progress.record_prediction(1, "wider", correct=True, clock=lambda: 1.0)
    _m39_save_old_exposure(generation, m39_consolidation_packs)
    archive = _m39_archived_bytes(generation)
    assert len(archive) == 1 and json.loads(archive[0][1])["body"] == "wider"
    stages = "SELECT * FROM stages ORDER BY lesson_id"
    places = "SELECT name, CAST(value AS BLOB), updated FROM places ORDER BY name"
    marker_query = "SELECT * FROM places WHERE name='__stage_layout__:39'"
    before_stages = _m39_sql(generation, stages)
    before_places = _m39_sql(generation, places)
    before_responses = _m39_responses(generation)
    assert before_responses == []
    assert _m39_sql(generation, marker_query) == []
    restore_space = _m39_startup_disk_full(generation, monkeypatch)

    def assert_late_only(client):
        assert [row[:4] for row in _m39_responses(generation)] == [
            (39, "prediction_after_reveal", _M39_ANSWER, 1)
        ]
        assert client.app.state.progress.get_prediction(39) is None
        assert client.app.state.progress.get_correct(39) is None
        assert _m39_archived_bytes(generation) == archive

    with _m39_managed(generation) as intro:
        assert "stage layout migration: database or disk is full" in caplog.messages
        _m39_resume(intro, "observe", 5, exposed=True)
        assert _m39_sql(generation, stages) == before_stages
        assert _m39_sql(generation, places) == before_places
        assert _m39_responses(generation) == before_responses
        restore_space()

        # Do not post /api/stage first: this write must translate the stage before classifying.
        _m39_call(intro, generation, _M39_ANSWER, after_reveal=True)
        _m39_saved(intro, generation, "observe", 5)
        [marker] = _m39_sql(generation, marker_query)
        assert marker[:2] == ("__stage_layout__:39", "intro")
        assert_late_only(intro)

        _m39_call(intro, generation, _M39_ANSWER, after_reveal=True, revised=True)
        _m39_saved(intro, generation, "observe", 5)
        assert _m39_sql(generation, marker_query) == [marker]
        assert_late_only(intro)
        response_rows = _m39_responses(generation)

    with _m39_managed(generation) as reopened:
        _m39_saved(reopened, generation, "observe", 5)
        assert _m39_sql(generation, marker_query) == [marker]
        assert _m39_responses(generation) == response_rows
        assert_late_only(reopened)


def test_m39_upgrade_preserves_an_existing_archive_and_moves_a_pending_answer(
    tmp_path, m39_consolidation_packs
):
    # An arbitrary unlisted stage still fails readiness and is not rewritten at public start.
    unknown = _m39_generation(tmp_path / "unknown")
    with closing(Progress(unknown / "progress.db", managed=True)) as progress:
        progress.record_stage(39, "bogus", 0)
    before = _m39_sql(unknown, "SELECT * FROM stages")
    refused = _m39_trial(unknown)
    assert refused.status_code == 503, refused.json()
    assert refused.json()["ready"] is False
    assert any("unknown stage 'bogus'" in error for error in refused.json()["errors"])
    assert _m39_sql(unknown, "SELECT * FROM stages") == before
    with _m39_managed(unknown):
        assert _m39_sql(unknown, "SELECT * FROM stages") == before

    generation = _m39_generation(tmp_path / "mixed")
    db = generation / "progress.db"
    with closing(Progress(db, managed=True)) as progress:
        progress.record_prediction(1, "wider", correct=True, clock=lambda: 1.0)
    with _m39_managed(generation, m39_consolidation_packs) as old:
        _m39_call(old, generation, _M39_OLD_ANSWER)
        _m39_saved(old, generation, "operate", 1)
    existing = _m39_archived_bytes(generation)
    assert len(existing) == 1 and json.loads(existing[0][1])["body"] == "wider"

    with closing(Progress(db, managed=True)) as progress:
        progress.record_check(1, "power", correct=False, clock=lambda: 2.0)
    before_responses = _m39_responses(generation)
    pending, saved_call = before_responses
    assert pending[:4] == (1, "check", "power", 0)
    assert saved_call[:4] == (39, "prediction", _M39_OLD_ANSWER, 1)

    _m39_ready(generation, retired=(
        {"lesson_id": 1, "kind": "check", "key": "power"}, *_m39_retired(_M39_OLD_ANSWER),
    ))
    assert _m39_responses(generation) == before_responses
    assert _m39_archived_bytes(generation) == existing
    with _m39_managed(generation) as intro:
        _m39_saved(intro, generation, "observe", 4)
        progress = intro.app.state.progress
        assert _m39_responses(generation) == []
        assert _m39_archived_rows(intro) == [saved_call]
        assert progress.get_prediction(39) is None
        assert progress.get_correct(39) is None
        assert {c["key"] for c in intro.app.state.lessons[39].choices} == set(_M39_KEYS)
        archive = _m39_archived_bytes(generation)
        assert len(archive) == 3
        assert existing[0] in archive
        [moved] = [row for row in progress.retired_answers() if row["kind"] == "check"]
        fields = ("lesson_id", "kind", "body", "correct", "updated")
        assert tuple(moved[field] for field in fields) == pending

    with _m39_managed(generation) as restarted:
        _m39_saved(restarted, generation, "observe", 4)
        assert _m39_archived_bytes(generation) == archive
        assert _m39_responses(generation) == []
        assert _m39_archived_rows(restarted) == [saved_call]
    _m39_ready(generation)
    assert _m39_archived_bytes(generation) == archive
    assert _m39_responses(generation) == []


@pytest.mark.parametrize("field", ["concept", "explain"])
def test_m39_residual_copy_teaches_cached_metadata_not_a_court_case(field):
    lesson = load_lesson_file(PACK_M39)
    copy = lesson.concept if field == "concept" else lesson.stages[field]
    assert re.search(r"\bcach(?:e|ed)\b", copy, re.I), copy
    assert re.search(r"\b(?:metadata|beacons?|counts?)\b", copy, re.I), copy
    assert re.search(r"\b(?:payload|what people send|traffic)\b", copy, re.I), copy
    assert not _BARE_NOT_RADIO.search(copy), copy
    assert not re.search(
        r"\b(?:joffe|wiretap|2510|2511|(?:9th|ninth)\s+circuit)\b|\b18\s+u\.?s\.?c\.?",
        copy, re.I,
    ), copy


def test_m39_keeps_the_nmcli_source_not_legal_citations():
    raw = yaml.safe_load(PACK_M39.read_text(encoding="utf-8"))
    sources = raw["sources"]
    assert any("networkmanager.dev" in s["url"] and "nmcli" in s["title"].lower()
               for s in sources), sources
    legal_hosts = re.compile(
        r"\b(?:uscourts\.gov|supremecourt\.gov|uscode\.house\.gov|govinfo\.gov|law\.cornell\.edu)\b",
        re.I,
    )
    legal_only = [s["title"] for s in sources
                  if _CASE_COURT_OR_STATUTE.search(s["title"]) or legal_hosts.search(s["url"])]
    assert not legal_only, legal_only
