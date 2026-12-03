# ABOUTME: Tests the ADS-B backend — parsing SBS lines, tracking aircraft, range/bearing geometry.
# ABOUTME: The dump1090 feed is a fake at the boundary; no radio / no dump1090 is honest, not faked.

from itertools import count
from types import SimpleNamespace

import pytest

import sigint101.adsb as adsb_module
from sigint101.adsb import (
    DEFAULT_ADSB_HZ,
    AdsbDecoder,
    AdsbUnavailable,
    AircraftTracker,
    great_circle,
    parse_sbs_message,
)

# Real dump1090-fa BaseStation (SBS-1) lines. The field layout, the trailing 'H' on a geometric
# altitude, the 8-char space-padded callsign and the -1/0 flags are exactly what net_io.c emits;
# one aircraft (hex A1B2C3) sends its identity (MSG,1), position (MSG,3) and velocity (MSG,4).
IDENT = ("MSG,1,1,1,A1B2C3,1,2026/10/28,10:15:00.000,2026/10/28,10:15:00.100,"
         "UAL123  ,,,,,,,,0,0,0,0")
POSITION = ("MSG,3,1,1,A1B2C3,1,2026/10/28,10:15:01.000,2026/10/28,10:15:01.100,"
            ",37000,,,37.61950,-122.38680,,,0,0,0,0")
VELOCITY = ("MSG,4,1,1,A1B2C3,1,2026/10/28,10:15:02.000,2026/10/28,10:15:02.100,"
            ",,450,118,,,-832,,0,0,0,0")
# A geometric altitude carries a trailing 'H'; a surveillance-ID message carries the squawk.
POS_GEOM = ("MSG,3,1,1,DDEEFF,1,2026/10/28,10:15:03.000,2026/10/28,10:15:03.100,"
            ",39000H,,,37.80000,-122.40000,,,0,0,0,0")
SQUAWK = ("MSG,6,1,1,A1B2C3,1,2026/10/28,10:15:04.000,2026/10/28,10:15:04.100,"
          ",12000,,,,,,2200,0,0,0,0")


def test_parse_identity_reads_the_callsign():
    m = parse_sbs_message(IDENT)
    assert m is not None
    assert m.msg_type == 1
    assert m.hex_ident == "A1B2C3"
    assert m.callsign == "UAL123"          # trailing pad stripped
    assert m.altitude_ft is None


def test_parse_position_reads_altitude_and_latlon():
    m = parse_sbs_message(POSITION)
    assert m.msg_type == 3
    assert m.altitude_ft == 37000
    assert m.lat == pytest.approx(37.61950)
    assert m.lon == pytest.approx(-122.38680)
    assert m.callsign is None


def test_parse_strips_the_geometric_altitude_suffix():
    m = parse_sbs_message(POS_GEOM)
    assert m.altitude_ft == 39000          # the trailing 'H' is not part of the number
    assert m.hex_ident == "DDEEFF"


def test_parse_velocity_reads_speed_and_track():
    m = parse_sbs_message(VELOCITY)
    assert m.msg_type == 4
    assert m.ground_speed_kt == pytest.approx(450)
    assert m.track_deg == pytest.approx(118)


def test_parse_reads_the_squawk():
    m = parse_sbs_message(SQUAWK)
    assert m.squawk == "2200"


def test_parse_skips_non_message_lines():
    assert parse_sbs_message("") is None
    assert parse_sbs_message("not,a,sbs,line") is None
    # dump1090 also emits STA/ID/CLK records; they are not aircraft messages.
    assert parse_sbs_message("STA,,1,1,A1B2C3,1,,,,,,,,,,,,,,,,") is None
    assert parse_sbs_message("ID,,1,1,A1B2C3,1,,,,,UAL123,,,,,,,,,,,") is None


def test_parse_rejects_a_message_with_no_hex_ident():
    broken = IDENT.replace("A1B2C3", "")
    assert parse_sbs_message(broken) is None


def test_tracker_merges_identity_position_and_velocity():
    t = AircraftTracker()
    for line in (IDENT, POSITION, VELOCITY):
        t.absorb(parse_sbs_message(line), now=100.0)
    planes = t.aircraft(now=100.0)
    assert len(planes) == 1
    a = planes[0]
    assert a.hex_ident == "A1B2C3"
    assert a.callsign == "UAL123"
    assert a.altitude_ft == 37000
    assert a.ground_speed_kt == pytest.approx(450)
    assert a.lat == pytest.approx(37.61950)
    assert a.message_count == 3


def test_tracker_separates_two_aircraft():
    t = AircraftTracker()
    t.absorb(parse_sbs_message(POSITION), now=1.0)
    t.absorb(parse_sbs_message(POS_GEOM), now=1.0)
    assert {a.hex_ident for a in t.aircraft(now=1.0)} == {"A1B2C3", "DDEEFF"}


def test_tracker_prunes_aircraft_not_heard_recently():
    t = AircraftTracker()
    t.absorb(parse_sbs_message(POSITION), now=0.0)
    # Heard at t=0; by t=120s with a 60s window it has aged out of the live picture.
    assert t.aircraft(now=120.0, max_age_s=60.0) == []


def test_tracker_keeps_a_field_when_a_later_message_omits_it():
    t = AircraftTracker()
    t.absorb(parse_sbs_message(POSITION), now=1.0)   # sets altitude + position
    t.absorb(parse_sbs_message(VELOCITY), now=2.0)   # carries no altitude
    a = t.aircraft(now=2.0)[0]
    assert a.altitude_ft == 37000                    # not clobbered by the velocity message


def test_tracker_ignores_a_none_message():
    t = AircraftTracker()
    t.absorb(None, now=1.0)
    assert t.aircraft(now=1.0) == []


def test_tracker_holds_at_most_roster_cap_aircraft():
    tracker = AircraftTracker()
    for i in range(1001):
        hex_ident = f"{i + 1:06X}"
        message = parse_sbs_message(IDENT.replace("A1B2C3", hex_ident))
        tracker.absorb(message, now=i * 0.01)
        assert hex_ident in tracker._by_hex

    assert len(tracker._by_hex) == 1000
    assert "000001" not in tracker._by_hex
    assert getattr(adsb_module, "ROSTER_CAP", None) == 1000


def test_tracker_over_its_cap_drops_the_least_recently_heard_aircraft(monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(adsb_module, "ROSTER_CAP", 3, raising=False)
        tracker = AircraftTracker()

    # Hearing the first aircraft again makes the second one the least recent.
    for now, hex_ident in enumerate(("A1B2C3", "A1B2C4", "A1B2C5", "A1B2C3", "A1B2C6")):
        tracker.absorb(parse_sbs_message(IDENT.replace("A1B2C3", hex_ident)), now=now)

    assert tracker._by_hex.keys() == {"A1B2C3", "A1B2C5", "A1B2C6"}


def test_tracker_forgets_aircraft_outside_its_window_on_the_next_message():
    tracker = AircraftTracker()
    for i in range(10):
        tracker.absorb(parse_sbs_message(IDENT.replace("A1B2C3", f"{i + 1:06X}")), now=0.0)

    tracker.absorb(parse_sbs_message(IDENT), now=60.0)
    assert len(tracker._by_hex) == 11

    tracker.absorb(parse_sbs_message(POS_GEOM), now=60.5)
    assert len(tracker._by_hex) == 2
    assert tracker._by_hex.keys() == {"A1B2C3", "DDEEFF"}
    assert getattr(tracker, "max_age_s", None) == 60.0


def test_great_circle_one_degree_of_latitude_is_sixty_nautical_miles():
    dist, bearing = great_circle(0.0, 0.0, 1.0, 0.0)
    assert dist == pytest.approx(60.0, abs=0.1)
    assert bearing == pytest.approx(0.0, abs=0.5)    # due north


def test_great_circle_one_degree_of_longitude_at_equator_bears_east():
    dist, bearing = great_circle(0.0, 0.0, 0.0, 1.0)
    assert dist == pytest.approx(60.0, abs=0.1)
    assert bearing == pytest.approx(90.0, abs=0.5)   # due east


class FakeFeed:
    """Stands in for the dump1090 process + SBS socket at the boundary."""

    def __init__(self, lines):
        self.stdout = iter(lines)
        self.terminated = False

    def poll(self):
        return 0 if self.terminated else None

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        return 0


def _decoder(lines, **kw):
    kw.setdefault("radio_present", lambda: True)
    kw.setdefault("which", lambda name: "/usr/bin/" + name)
    return AdsbDecoder(spawn=lambda device: FakeFeed(lines), **kw)


def test_decoder_builds_the_picture_from_the_feed():
    dec = _decoder([IDENT, "garbage line", POSITION, VELOCITY])
    dec.start()
    dec.drain()
    planes = dec.aircraft()
    assert len(planes) == 1
    assert planes[0]["callsign"] == "UAL123"
    assert planes[0]["altitude_ft"] == 37000


def test_decoder_builds_its_tracker_with_its_own_window():
    dec = _decoder([], max_age_s=5.0)
    before_clear = getattr(dec._tracker, "max_age_s", None)
    dec._clear()
    assert (before_clear, getattr(dec._tracker, "max_age_s", None)) == (5.0, 5.0)

    dec._tracker.absorb(parse_sbs_message(IDENT), now=0.0)
    dec._tracker.absorb(parse_sbs_message(POS_GEOM), now=5.5)
    assert dec._tracker._by_hex.keys() == {"DDEEFF"}


def test_decoder_reports_an_aircraft_again_once_the_tracker_dropped_it(monkeypatch):
    monkeypatch.setattr(adsb_module, "ROSTER_CAP", 3, raising=False)
    monkeypatch.setattr(adsb_module, "time", SimpleNamespace(
        time=count().__next__, monotonic=adsb_module.time.monotonic))
    a, b, c, d = "A1B2C3", "A1B2C4", "A1B2C5", "A1B2C6"
    lines = [IDENT.replace("A1B2C3", key) for key in (a, a, b, c, d, a)]
    dec = _decoder(lines)
    reported = []
    dec.on_reception = lambda item: reported.append(item["hex_ident"])
    dec.start()
    try:
        dec.drain()
        assert reported == [a, b, c, d, a]
    finally:
        dec.stop()


def _read_through_clock_step(monkeypatch, *, step, silence):
    wall_time, elapsed = 10_000.0, 100.0
    monkeypatch.setattr(adsb_module, "time", SimpleNamespace(
        time=lambda: wall_time, monotonic=lambda: elapsed))

    def lines():
        nonlocal wall_time, elapsed
        yield POSITION
        wall_time += step + silence
        elapsed += silence
        yield POS_GEOM
        wall_time += 1
        elapsed += 1
        yield VELOCITY

    dec = _decoder(lines())
    reported = []
    dec.on_reception = lambda item: reported.append(item["hex_ident"])
    dec.start()
    try:
        dec.drain()
        return {p["hex_ident"]: p for p in dec.aircraft()}, reported
    finally:
        dec.stop()


def test_decoder_keeps_an_aircraft_through_a_forward_clock_step(monkeypatch):
    a, b = "A1B2C3", "DDEEFF"
    planes, reported = _read_through_clock_step(monkeypatch, step=120, silence=1)

    assert planes.keys() == {a, b}
    assert (planes[a]["lat"], planes[a]["lon"]) == pytest.approx((37.61950, -122.38680))
    assert planes[a]["message_count"] == 2
    assert reported == [a, b]


def test_decoder_ages_out_by_elapsed_time_through_a_backward_clock_step(monkeypatch):
    a, b = "A1B2C3", "DDEEFF"
    for silence, expected_reports, expected_count in ((30, [a, b], 2), (61, [a, b, a], 1)):
        planes, reported = _read_through_clock_step(monkeypatch, step=-120, silence=silence)

        assert reported == expected_reports, f"after {silence}s of elapsed silence"
        assert planes[a]["message_count"] == expected_count


def test_decoder_computes_range_and_bearing_from_the_receiver():
    # Receiver one degree of latitude south of the aircraft -> ~60 nm due north.
    dec = _decoder([POSITION], receiver_lat=36.61950, receiver_lon=-122.38680)
    dec.start()
    dec.drain()
    a = dec.aircraft()[0]
    assert a["range_nm"] == pytest.approx(60.0, abs=0.5)
    assert a["bearing_deg"] == pytest.approx(0.0, abs=1.0)


def test_decoder_leaves_range_none_without_a_receiver_location():
    dec = _decoder([POSITION])
    dec.start()
    dec.drain()
    a = dec.aircraft()[0]
    assert a["range_nm"] is None and a["bearing_deg"] is None


def test_decoder_refuses_without_a_radio():
    dec = _decoder([], radio_present=lambda: False)
    with pytest.raises(AdsbUnavailable):
        dec.start()


def test_decoder_refuses_when_dump1090_is_missing():
    dec = _decoder([], which=lambda name: None)
    with pytest.raises(AdsbUnavailable):
        dec.start()


def test_decoder_refuses_once_released():
    dec = _decoder([POSITION])
    dec.release()
    with pytest.raises(AdsbUnavailable):
        dec.start()
    dec.resume()
    dec.start()
    dec.drain()
    assert dec.aircraft()[0]["hex_ident"] == "A1B2C3"


def test_release_clears_the_picture():
    dec = _decoder([POSITION])
    dec.start()
    dec.drain()
    assert dec.aircraft()
    dec.release()
    assert dec.aircraft() == []


def test_stop_reaps_the_feed_and_releases_the_dongle():
    box = {}

    def spawn(device):
        box["f"] = FakeFeed([POSITION])
        return box["f"]

    dec = AdsbDecoder(spawn=spawn, radio_present=lambda: True,
                      which=lambda name: "/usr/bin/" + name)
    dec.start()
    dec.drain()
    dec.stop()
    assert box["f"].terminated is True
    assert dec.running is False


def test_a_reader_error_is_recorded_not_swallowed():
    class RaisingFeed(FakeFeed):
        def __init__(self):
            def boom():
                raise OSError("socket died")
                yield  # pragma: no cover
            self.stdout = boom()
            self.terminated = False

    dec = AdsbDecoder(spawn=lambda d: RaisingFeed(), radio_present=lambda: True,
                      which=lambda name: "/usr/bin/" + name)
    dec.start()
    dec.drain()
    assert dec.error == "socket died"


def test_default_adsb_frequency_is_1090_mhz():
    assert DEFAULT_ADSB_HZ == 1_090_000_000


# --- the SBS feed survives a quiet sky, and ends when dump1090 does ---------------------------


class _Dump1090:
    """dump1090 at the process boundary: alive until told otherwise."""

    args = ["dump1090-fa", "--device-index", "0", "--net"]

    def __init__(self):
        self.code = None

    def poll(self):
        return self.code

    def terminate(self):
        self.code = -15

    def kill(self):
        self.code = -9

    def wait(self, timeout=None):
        return self.code


def _feed_pair(timeout=0.2):
    import socket

    from sigint101.adsb import _Feed
    ours, theirs = socket.socketpair()
    ours.settimeout(timeout)                      # as create_connection(timeout=...) leaves it
    proc = _Dump1090()
    return _Feed(proc, ours), theirs, proc


def _reading(feed):
    import threading
    got = []
    reader = threading.Thread(target=lambda: got.extend(feed.stdout), daemon=True)
    reader.start()
    return reader, got


def test_sbs_feed_keeps_reading_through_a_quiet_spell():
    # No aircraft for a second is an empty sky, not an ended feed. The reader used to take the
    # socket's 1 s timeout as end-of-stream and stop for good while dump1090 ran on.
    import time
    feed, theirs, _ = _feed_pair()
    reader, got = _reading(feed)
    time.sleep(0.7)                               # several timeouts with nothing to read
    theirs.sendall((POSITION + "\n").encode())
    deadline = time.monotonic() + 2.0
    while not got and time.monotonic() < deadline:
        time.sleep(0.02)
    assert got == [POSITION]
    feed.terminate()
    theirs.close()
    reader.join(timeout=2.0)
    assert not reader.is_alive()


def test_sbs_feed_ends_when_dump1090_dies():
    feed, theirs, proc = _feed_pair()
    reader, _ = _reading(feed)
    proc.code = 1
    reader.join(timeout=2.0)
    assert not reader.is_alive()
    feed.terminate()
    theirs.close()
