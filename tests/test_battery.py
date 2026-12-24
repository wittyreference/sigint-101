# ABOUTME: Tests the battery gauge: the vendor's 3S voltage-to-percent curve, charging from the
# ABOUTME: current's sign, the honest None when nothing measures, and the status bar it feeds.

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from sigint101 import battery
from sigint101.app import create_app
from sigint101.battery import BatteryGauge, BatteryReading, percent_from_voltage
from sigint101.hardware import RadioProbe
from tests.test_strongest_stations import _browser_value, _wait_for_render
from tests.test_strongest_stations import station_browser as station_browser

FIXTURES = Path(__file__).resolve().parent / "fixtures"
FIXTURE_PACKS = FIXTURES / "lesson_packs"

# --- the vendor curve -----------------------------------------------------------


def test_percent_follows_the_vendors_linear_3s_curve():
    # Waveshare's INA219.py demo: p = (bus_voltage - 9) / 3.6 * 100, so 9 V is empty and
    # 12.6 V (the 3S charge voltage) is full.
    assert percent_from_voltage(9.0) == 0
    assert percent_from_voltage(10.8) == 50
    assert percent_from_voltage(12.6) == 100


def test_percent_is_clamped_to_the_gauge():
    # A charger can lift the bus above 12.6 V and a sagging pack can sit under 9 V; the vendor
    # demo clamps both rather than show 104 % or -3 %.
    assert percent_from_voltage(12.9) == 100
    assert percent_from_voltage(8.4) == 0


def test_percent_is_a_whole_number():
    assert percent_from_voltage(12.328) == 92


class _Clocks:
    mono = 100.0


# --- the status bar on every page, and /api/battery -----------------------------


class _FixedGauge:
    """An app-boundary stand-in for the gauge: hands the console a reading, or none."""

    def __init__(self, reading, reason=""):
        self._reading = reading
        self.reason = reason

    def read(self):
        return self._reading


def _client(tmp_path, gauge):
    app = create_app(pack_dir=FIXTURE_PACKS, data_dir=tmp_path,
                     probe=lambda: RadioProbe(False, "lsusb", "no RTL2832U on USB bus"),
                     battery_gauge=gauge)
    return TestClient(app)


def _batt_value(html):
    import re
    return re.search(r'readout--batt.*?readout__value">(.*?)</span>', html, re.S).group(1)


@pytest.mark.parametrize("path", ["/", "/unit/1", "/lesson/1", "/exam", "/operate/waterfall"])
def test_every_page_shows_the_measured_battery(tmp_path, path):
    reading = BatteryReading(voltage=12.328, current_a=0.114, percent=92, charging=True)
    with _client(tmp_path, _FixedGauge(reading)) as client:
        html = client.get(path).text
    assert _batt_value(html) == "92%"
    assert 'batt__fill" style="width: 92%"' in html
    assert "12.33 V" in html


def test_the_error_page_shows_the_measured_battery_too(tmp_path):
    reading = BatteryReading(voltage=12.328, current_a=0.114, percent=92, charging=True)
    with _client(tmp_path, _FixedGauge(reading)) as client:
        html = client.get("/unit/99", headers={"accept": "text/html"}).text
    assert _batt_value(html) == "92%"


def test_no_reading_shows_a_dash_on_every_page(tmp_path):
    with _client(tmp_path, _FixedGauge(None, "INA219 unavailable")) as client:
        html = client.get("/").text
    assert _batt_value(html) == "&mdash;"
    assert "batt--low" not in html


def test_the_bolt_shows_only_while_charging(tmp_path):
    charging = BatteryReading(voltage=12.3, current_a=0.11, percent=92, charging=True)
    draining = BatteryReading(voltage=11.4, current_a=-0.6, percent=67, charging=False)
    with _client(tmp_path, _FixedGauge(charging)) as client:
        on = client.get("/").text
    with _client(tmp_path, _FixedGauge(draining)) as client:
        off = client.get("/").text
    assert 'class="batt__bolt" aria-hidden="true">' in on
    assert 'class="batt__bolt" aria-hidden="true" hidden>' in off


def test_a_low_battery_takes_the_low_style(tmp_path):
    low = BatteryReading(voltage=9.4, current_a=-0.6, percent=11, charging=False)
    with _client(tmp_path, _FixedGauge(low)) as client:
        html = client.get("/").text
    assert "readout--batt batt batt--low" in html


def test_api_battery_returns_the_reading(tmp_path):
    reading = BatteryReading(voltage=12.328, current_a=0.114, percent=92, charging=True)
    with _client(tmp_path, _FixedGauge(reading)) as client:
        body = client.get("/api/battery").json()
    assert body == {"present": True, "percent": 92, "voltage": 12.328, "current_a": 0.114,
                    "charging": True, "low": False}


def test_api_battery_says_absent_with_the_reason(tmp_path):
    with _client(tmp_path, _FixedGauge(None, "INA219 unavailable")) as client:
        body = client.get("/api/battery").json()
    assert body == {"present": False, "reason": "INA219 unavailable"}


@pytest.mark.slow
@pytest.mark.parametrize("theme", ("dark", "sunlight", "red-night"))
def test_lesson_stage_live_header_after_delayed_read(tmp_path, station_browser, theme):
    browser, fenced, pages = station_browser
    reading = BatteryReading(voltage=12.0, current_a=-0.1, percent=84, charging=False)
    gauge = _FixedGauge(None)
    app = create_app(data_dir=tmp_path, battery_gauge=gauge,
                     probe=lambda: RadioProbe(False, "lsusb", "no RTL2832U"),
                     list_devices=lambda: ())
    with TestClient(app) as client:
        arrival = client.get("/lesson/1")
        gauge._reading = reading
        measured = client.get("/api/battery")
        prerendered = client.get("/lesson/1")
    assert arrival.is_success and prerendered.is_success
    assert _batt_value(arrival.text) == "&mdash;"
    assert _batt_value(prerendered.text) == "84%"
    assert measured.is_success and measured.json() == reading.as_dict()

    # Only markup and static assets go through the offline render fence. The console stays
    # in-process; the page's battery reply is released after the initially blank header paints.
    api = {
        "/api/opened": {"opened": True},
        "/api/stage": {"recorded": True},
        "/api/tuning": {"tuned": True, "lesson_id": 1},
        "/api/hardware": {"present": False, "state": "absent", "ppm": None},
        "/api/spectrum": {"available": False, "reason": "no RTL-SDR"},
        "/api/power": {"active": False},
    }
    script = browser.call("Page.addScriptToEvaluateOnNewDocument", {"source": f"""
      (() => {{
        localStorage.setItem("sigint101.theme", {json.dumps(theme)});
        const api = {json.dumps(api)};
        const json = body => new Response(JSON.stringify(body),
          {{headers: {{'content-type': 'application/json'}}}});
        window.batteryGets = [];
        const delayed = new Promise(resolve => {{
          window.releaseBattery = () => resolve({json.dumps(measured.json())});
        }});
        window.fetch = (input, init) => {{
          const path = new URL(input.url || input, location.href).pathname;
          if (path === "/api/battery") {{
            window.batteryGets.push(init?.method || "GET");
            return delayed.then(json);
          }}
          if (path in api) return Promise.resolve(json(api[path]));
          return Promise.reject(new Error("Unexpected offline API: " + path));
        }};
      }})();
    """})
    inspect = """(() => {
      const panel = document.querySelector(".stage-panel:not([hidden])");
      const gauge = document.querySelector(".readout--batt");
      const val = gauge.querySelector(".readout__value");
      const fit = el => {
        if (!el?.checkVisibility()) return false;
        const {left, top, right, bottom} = el.getBoundingClientRect();
        if (!(0 <= left && left < right && right <= 800 &&
              0 <= top && top < bottom && bottom <= 480)) return false;
        return el.contains(document.elementFromPoint((left + right) / 2, (top + bottom) / 2));
      };
      const controls = [...panel.querySelectorAll("[data-nav], [data-complete]")]
        .filter(el => el.checkVisibility());
      return {percent: val.textContent.trim(), fill: gauge.querySelector(".batt__fill").style.width,
        title: gauge.title, count: [...document.querySelectorAll(".readout--batt .readout__value")]
          .filter(fit).length, visible: fit(gauge) && fit(val),
        back: fit(document.querySelector(".btn-back")),
        controls: controls.length > 0 && controls.every(fit),
        theme: document.querySelector(".app").dataset.theme,
        stage: panel.dataset.stage, snr: document.querySelector(".readout--snr")?.textContent,
        gets: window.batteryGets, beforeTick: performance.now() < 30000};
    })()"""

    def navigate(case, markup):
        path = f"/lesson/1?case={case}-{theme}"
        pages[path] = markup.content
        url = fenced + path
        reply = browser.call("Page.navigate", {"url": url})
        assert not reply.get("errorText"), reply
        _wait_for_render(browser, f"""location.href === {json.dumps(url)} &&
            document.readyState === 'complete' && !!window.StatusBar""", bool,
                         "offline lesson did not load its scripts")
        _browser_value(browser, "document.fonts.ready.then(() => true)")
        return _browser_value(browser, inspect)

    def assert_measured(view):
        assert (view["percent"], view["fill"], view["title"]) == ("84%", "84%", "Battery 12.00 V")
        assert view["theme"] == theme
        assert view["visible"] and view["count"] == 1 and view["beforeTick"]
        assert view["back"] and view["controls"]

    try:
        assert_measured(navigate("ssr", prerendered))
        initial = navigate("delayed", arrival)
        assert initial["percent"] == "—" and initial["stage"] == "frame"
        _browser_value(browser, """new Promise(resolve => {
          window.releaseBattery();
          requestAnimationFrame(() => requestAnimationFrame(() => resolve(true)));
        })""")
        live = _browser_value(browser, inspect)
        # Walk the Frame and Demo text to the live waterfall, where SNR is visible.
        for number in range(2, 10):
            assert _browser_value(browser, """(() => {
              const next = document.querySelector(".stage-panel:not([hidden]) [data-nav='next']");
              const r = next.getBoundingClientRect();
              if (!next.contains(document.elementFromPoint(r.x+r.width/2, r.y+r.height/2)))
                return false;
              next.click();
              return true;
            })()""")
            _wait_for_render(browser,
                             "document.querySelector('.stage-panel:not([hidden])')?.dataset.screen",
                             lambda screen: screen == str(number), f"Next did not open {number}")
        _browser_value(browser, "window.StatusBar.setSnr(18.5)")
        later = _browser_value(browser, inspect)
        assert later["stage"] == "demo"
        assert later["snr"] == "SNR 18.5 dB" and later["back"] and later["controls"]
        assert_measured(live)
        assert live["gets"] == ["GET"]
        assert_measured(later)
        assert later["gets"] == ["GET"]
    finally:
        browser.call("Page.removeScriptToEvaluateOnNewDocument",
                     {"identifier": script["identifier"]})


# Datasheet-based bytes (TI SBOS448G, sections 8.5.1 and 8.6.3), not bench captures.
# Bus 3082 x 4 mV with CNVR set. R2 is 0.1 ohm on the Waveshare 3S schematic.
INA219_CHARGING = {
    0x01: b"\x04\x74",  # 1140 x 10 µV
    0x02: b"\x60\x52",  # 12.328 V
    0x03: b"\x02\xbe",  # 702 x 2 mW
    0x04: b"\x04\x74",  # 1140 x 100 µA
    0x05: b"\x10\x00",  # Existing calibration 4096, 100 µA per current count
}


class _ReadOnlyBus:
    """An SMBus double which exposes only register reads and close."""

    def __init__(self, number, registers):
        assert number == 1
        self.registers = registers
        self.reads = []
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.closed = True

    def read_i2c_block_data(self, address, register, length):
        assert (address, length) == (0x41, 2)
        self.reads.append(register)
        value = self.registers[register]
        if isinstance(value, OSError):
            raise value
        return list(value)


def _fake_ina219(monkeypatch, registers):
    buses = []

    def connect(number):
        bus = _ReadOnlyBus(number, registers)
        buses.append(bus)
        return bus

    monkeypatch.setitem(sys.modules, "smbus2", SimpleNamespace(SMBus=connect))
    return buses


def test_ina219_decodes_datasheet_byte_order_and_calibrated_scaling():
    bus = _ReadOnlyBus(1, INA219_CHARGING)
    sample = battery.read_ina219(bus)

    assert sample.voltage == pytest.approx(12.328)
    assert sample.shunt_voltage == pytest.approx(0.0114)
    assert sample.current_a == pytest.approx(0.114)
    assert sample.power_w == pytest.approx(1.404)
    assert set(bus.reads) == set(INA219_CHARGING)


def test_ina219_current_is_signed_and_power_is_unsigned():
    # A second existing calibration doubles the calibration word, halving both LSBs.
    # Negative one shunt count produces negative two current counts.
    registers = INA219_CHARGING | {
        0x01: b"\xff\xff",
        0x03: b"\x00\x00",
        0x04: b"\xff\xfe",
        0x05: b"\x20\x00",
    }
    sample = battery.read_ina219(_ReadOnlyBus(1, registers))
    assert sample.shunt_voltage == pytest.approx(-0.00001)
    assert sample.current_a == pytest.approx(-0.0001)
    # At 25.6 V and 1.2801 A, the unsigned power word has its high bit set.
    high_bus_voltage = registers | {
        0x01: b"\x32\x01",  # 12801 shunt counts
        0x02: b"\xc8\x02",
        0x03: b"\x80\x02",
        0x04: b"\x64\x02",  # 25602 current counts
    }
    sample = battery.read_ina219(_ReadOnlyBus(1, high_bus_voltage))
    assert sample.power_w == pytest.approx(32.770)


def test_uncalibrated_ina219_reads_pack_current_from_shunt(monkeypatch):
    registers = INA219_CHARGING | {
        0x01: b"\xe7\xc8",  # -6200 x 10 µV / 0.1 ohm = -0.62 A
        0x02: b"\x59\x12",  # 2850 x 4 mV with CNVR set
        0x03: b"\x00\x00",
        0x04: b"\x00\x00",
        0x05: b"\x00\x00",
    }
    buses = _fake_ina219(monkeypatch, registers)
    gauge = BatteryGauge()
    reading = gauge.read()
    assert reading is not None
    assert reading.voltage == pytest.approx(11.4)
    assert reading.current_a == pytest.approx(-0.62)
    assert reading.percent == 67
    assert reading.charging is False
    assert len(buses) == 1 and buses[0].closed
    assert battery.read_ina219(_ReadOnlyBus(1, registers)).power_w is None


@pytest.mark.parametrize("bad_register,replacement,reason", [
    (0x02, b"\x60\x50", "conversion"),
    (0x02, b"\x60\x53", "overflow"),
    (0x04, b"\x04", "short"),
    (0x01, OSError("Remote I/O error"), "Remote I/O error"),
])
def test_ina219_measurement_failure_clears_the_cached_reading(
        monkeypatch, bad_register, replacement, reason):
    registers = INA219_CHARGING.copy()
    buses = _fake_ina219(monkeypatch, registers)
    clocks = _Clocks()
    gauge = BatteryGauge(clock=lambda: clocks.mono)
    assert gauge.read().percent == 92
    assert gauge.read().percent == 92
    assert len(buses) == 1 and buses[0].closed
    registers[bad_register] = replacement
    clocks.mono += 10
    assert gauge.read() is None
    assert reason in gauge.reason
    assert gauge.read() is None
    assert len(buses) == 2 and buses[1].closed


def test_console_uses_the_ina219_for_page_and_api(tmp_path, monkeypatch):
    buses = _fake_ina219(monkeypatch, INA219_CHARGING)
    app = create_app(pack_dir=FIXTURE_PACKS, data_dir=tmp_path)
    with TestClient(app) as client:
        response = client.get("/api/battery")
        assert response.status_code == 200
        body = response.json()
        assert body["present"] and body["charging"] and body["percent"] == 92
        assert body["current_a"] == pytest.approx(0.114)
        assert _batt_value(client.get("/operate/waterfall").text) == "92%"
    assert len(buses) == 1 and buses[0].closed



def test_unavailable_ina219_reports_unknown_on_page_and_api(tmp_path):
    app = create_app(pack_dir=FIXTURE_PACKS, data_dir=tmp_path)
    with TestClient(app) as client:
        body = client.get("/api/battery").json()
        assert body["present"] is False
        assert "I2C bus is unavailable" in body["reason"]
        assert _batt_value(client.get("/").text) == "&mdash;"


def test_read_battery_once_reads_config_register_and_supports_smbus_fallback(monkeypatch):
    # Read-only config register 0x00 alongside uncached INA219 reading; falls back to
    # python3-smbus wrapped in contextlib.closing when smbus2 is unavailable.
    registers = INA219_CHARGING | {0x00: b"\x39\x9f"}
    closed = []

    class _LegacySmbus:
        """Minimal python3-smbus stand-in: has close() and read_i2c_block_data, no __enter__."""

        def __init__(self, number):
            assert number == 1
            self.reads = []

        def read_i2c_block_data(self, address, register, length):
            assert (address, length) == (0x41, 2)
            self.reads.append(register)
            return list(registers[register])

        def close(self):
            closed.append(True)

    buses = []

    def make_legacy(number):
        b = _LegacySmbus(number)
        buses.append(b)
        return b

    monkeypatch.setitem(sys.modules, "smbus2", None)
    monkeypatch.setitem(sys.modules, "smbus", SimpleNamespace(SMBus=make_legacy))

    cfg, reading = battery.read_battery_once()
    assert cfg.raw == 0x399F
    assert cfg.mode == 0x07 and cfg.continuous_shunt_and_bus is True
    assert cfg.sadc == 0x03 and cfg.badc == 0x03
    assert reading is not None
    assert reading.voltage == pytest.approx(12.328)
    assert reading.charging is True
    assert closed == [True]
    assert 0x00 in buses[0].reads

    # Uncached: a second call reads the bus again immediately and sees updated registers.
    registers[0x00] = b"\x39\x9b"  # triggered mode (MODE=0b011)
    cfg2, reading2 = battery.read_battery_once()
    assert cfg2.raw == 0x399B
    assert cfg2.continuous_shunt_and_bus is False
    assert reading2 is None
    assert len(buses) == 2 and closed == [True, True]

    # CNVR unset in continuous mode raises ConversionNotReadyError carrying the read config.
    registers[0x00] = b"\x3f\xff"
    registers[0x02] = b"\x60\x50"  # CNVR bit 1 clear
    with pytest.raises(battery.ConversionNotReadyError) as exc_info:
        battery.read_battery_once()
    assert exc_info.value.config.raw == 0x3FFF
    assert exc_info.value.config.sadc == 0x0F and exc_info.value.config.badc == 0x0F
    assert len(buses) == 3 and closed == [True, True, True]
