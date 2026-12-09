# ABOUTME: Pins the PortaPack ADS-B comparison, fixed tune and scope narration limits.
# ABOUTME: Checks frozen and live views and distinct quiet, unplaced and unavailable poll states.

from html import unescape

from sigint101.adsb import AdsbDecoder
from sigint101.lessons import load_lesson_file
from tests.test_app import _aircraft, _StubAdsb
from tests.test_lesson_m49 import (
    PACK_DIR,
    assert_in_order,
    assert_unit_tile,
    check_pack,
    finish_without_reception,
    offline_client,
    page_html,
)
from tests.test_templates import _section

PACK = PACK_DIR / "52-portapack-adsb.yaml"

BENCH_ADSB_APP_PACKAGING = "built-in"
BENCH_ADSB_MAP_RESOURCE = "separate map file"
_TUNE = {"center_hz": 1_090_000_000, "span_hz": 2_000_000, "step_hz": 1_000_000}


def _load_pack():
    assert PACK.is_file(), f"missing lesson pack: {PACK.name}"
    return load_lesson_file(PACK)


def test_m52_uses_adsb_fixed_tune_and_in_band_antenna():
    lesson = _load_pack()
    check_pack(
        PACK, lesson, identity=(52, "portapack-adsb", "Two views of the sky", "consolidation"),
        hardware=["rtl-sdr", "portapack"], panels=["adsb"], fit=((58, 3), (35, 7)),
        choices=[("kit-list", "Kit aircraft list"), ("scope", "The Recon's ring plot"),
                 ("sweep", "The Recon's waterfall")],
        answer="scope",
        verdict="The ring plot uses both positions to show the aircraft's distance and direction.",
    )
    assert lesson.tune is not None
    assert {key: lesson.tune.get(key) for key in _TUNE} == _TUNE
    assert_in_order(lesson.stages["operate"], "Switch the kit off", "Fit a 700–2700 MHz antenna",
                    "Switch on", "Open Receive, then ADS-B", "No kit or app? Watch the Recon.")
    assert "No dot? Read the scope's message." in lesson.stages["observe"]
    explain = lesson.stages["explain"]
    assert "It needs the aircraft's position and the receiver's own position" in explain
    assert "A map needs its own files." in explain


def test_m52_missing_app_quiet_unplaced_and_unavailable_stay_distinct(tmp_path):
    lesson = _load_pack()
    aircraft = []
    with offline_client(tmp_path / "available", adsb_factory=lambda: _StubAdsb(aircraft)) as client:
        assert_unit_tile(page_html(client, "/unit/13"), lesson.id)
        html = page_html(client, "/lesson/52")
        frozen = _section(html, "predict")
        assert "instrument--frozen" in frozen and "decoder--frozen" in frozen
        assert "ADS-B on 1090 MHz" in frozen and "SKY HIDDEN" in frozen
        assert "data-adsb-panel" not in frozen and "<canvas" not in frozen
        for stage in ("operate", "observe"):
            live = _section(html, stage)
            assert "data-adsb-panel" in live and "data-adsb-dots" in live
            assert "1090<span>MHz</span>" in live
        explain = unescape(_section(html, "explain"))
        assert "A missing or gray ADS-B entry can mean a build needs matching app files" in explain

        # Finish before polling: the route does not require a live receiver or a plotted contact.
        finish_without_reception(client, lesson, html)

        response = client.get("/api/adsb")
        assert response.status_code == 200
        quiet = response.json()
        assert quiet["available"] is True and quiet["aircraft"] == []
        contact = {**_aircraft()[0], "lat": None, "lon": None,
                   "range_nm": None, "bearing_deg": None}
        aircraft.append(contact)
        response = client.get("/api/adsb")
        assert response.status_code == 200
        unplaced = response.json()
        assert unplaced["available"] is True and unplaced["receiver_located"] is True
        assert len(unplaced["aircraft"]) == 1
        heard = unplaced["aircraft"][0]
        assert heard["message_count"] > 0
        assert heard["range_nm"] is None and heard["bearing_deg"] is None

    with offline_client(
        tmp_path / "unavailable",
        adsb_factory=lambda: AdsbDecoder(radio_present=lambda: False, which=lambda name: name),
    ) as client:
        response = client.get("/api/adsb")
        assert response.status_code == 503
        unavailable = response.json()
        assert unavailable["available"] is False and unavailable["aircraft"] == []
        assert "RTL-SDR" in unavailable["reason"]
