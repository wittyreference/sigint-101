// ABOUTME: Tests the waterfall's scalers, tuning and station picker with node's built-in runner.
// ABOUTME: Browser-entry tests observe canvas history without comparing pixel colours.

// The waterfall's colour is the whole point of the panel: a bin's dB level, normalised to 0..1
// against the smoothed floor/ceiling, becomes a pixel colour. That mapping is pure arithmetic, so
// it is tested directly rather than by reading pixels back off a canvas double — a canvas double
// would mostly test the double. The unit formatters (Hz→MHz, dB) are the other pure decisions the
// panel makes about what a learner is shown.

const test = require("node:test");
const assert = require("node:assert");
const { readFileSync } = require("node:fs");
const vm = require("node:vm");
const panel = require("../sigint101/static/waterfall.js");

test("the colour scale runs blue at the floor and red at the ceiling", () => {
  // t=0 is the coldest bin (noise floor): no red, a dark blue. t=1 is the hottest (a carrier):
  // full red. The learner reads height-as-heat, so the ends must not drift.
  assert.equal(panel.colour(0), "rgb(0,0,60)");
  assert.equal(panel.colour(1), "rgb(245,30,0)");
});

test("the colour scale clamps out-of-range levels instead of producing junk", () => {
  // floor/ceiling are eased between sweeps, so a sudden bin can land just outside 0..1; the map
  // must clamp rather than emit an rgb() with negative or >255 channels.
  assert.equal(panel.colour(-5), panel.colour(0));
  assert.equal(panel.colour(5), panel.colour(1));
});

// Between the two ends the map crosses blue→cyan→green→yellow→red; every step must still land
// inside the 0..255 byte range a CSS rgb() accepts, or the browser silently drops the pixel.
test("every colour is a well-formed rgb() triple", () => {
  for (const t of [0, 0.1, 0.25, 0.4, 0.5, 0.6, 0.75, 0.9, 1]) {
    const c = panel.colour(t);
    const m = c.match(/^rgb\((\d+),(\d+),(\d+)\)$/);
    assert.ok(m, `not an rgb() triple: ${c}`);
    for (const chan of m.slice(1)) {
      const v = Number(chan);
      assert.ok(v >= 0 && v <= 255, `channel out of range in ${c}`);
    }
  }
});

// The two unit formatters. Humans read spans in MHz and levels in dB, so the unit and its
// precision travel with the number — a bare figure in the wrong unit is how a panel misleads.
test("a frequency is shown in MHz to one decimal, because that is how spans are read", () => {
  assert.equal(panel.formatMHz(106500000), "106.5 MHz");
  assert.equal(panel.formatMHz(88000000), "88.0 MHz");
  assert.equal(panel.formatMHz(1e9), "1000.0 MHz");
});

test("a dB figure is shown to one decimal", () => {
  assert.equal(panel.formatDb(3.14159), "3.1 dB");
  assert.equal(panel.formatDb(-46), "-46.0 dB");
  assert.equal(panel.formatDb(0), "0.0 dB");
});

// The gain meter's geometry: floor and peak dB mapped to positions on a fixed 60 dB track pinned a
// few dB above the peak. The gap between them (SNR) is the shaded band's height. This is the whole
// quantitative claim the panel makes, so it is tested rather than read off a laid-out DOM.
const close = (a, b) => assert.ok(Math.abs(a - b) < 0.01, `${a} != ${b}`);

test("the gain meter places floor and peak and sizes the SNR gap between them", () => {
  const g = panel.gainMeterGeometry(-70, -42); // hi = -38, span 60
  close(g.peakTop, 100 * 4 / 60);     // peak sits 4 dB below the top of the window
  close(g.floorTop, 100 * 32 / 60);   // floor is 32 dB below the top
  close(g.gapTop, g.peakTop);         // the gap band starts at the peak line
  close(g.gapHeight, g.floorTop - g.peakTop);
  close(g.gapDb, 28);                 // -42 - (-70)
});

test("turning the gain up (a wider gap) grows the shaded band; a closing gap shrinks it", () => {
  const wide = panel.gainMeterGeometry(-75, -40);
  const narrow = panel.gainMeterGeometry(-55, -40);
  assert.ok(wide.gapHeight > narrow.gapHeight);
  assert.ok(wide.gapDb > narrow.gapDb);
});

test("a floor below the window clamps to the track instead of overflowing it", () => {
  const g = panel.gainMeterGeometry(-200, -42); // floor far below the 60 dB window
  close(g.floorTop, 100);              // clamped to the bottom
  assert.ok(g.gapHeight <= 100);
});

// The meter's three readings — PEAK over its line, the SNR on the band, FLOOR under its line — must
// never overlap or leave the track, whatever the SNR. Near 3 dB the band is ~4 px tall and the SNR
// reading used to cover the top of the FLOOR value. The lines stay at their true dB positions; only
// the labels give way. Sizes are the ones measured on M2 at 800x480: a 77 px track, 18.8 px
// PEAK/FLOOR rows and a 17 px SNR reading.
const TRACK = 77;
const LABELS = { peak: 18.8, snr: 17, floor: 18.8 };

function placed(snrDb) {
  const g = panel.gainMeterGeometry(-30 - snrDb, -30, 60, 14);
  const peakY = g.peakTop / 100 * TRACK;
  const floorY = g.floorTop / 100 * TRACK;
  return { peakY, floorY, tops: panel.meterLabelTops(TRACK, peakY, floorY, LABELS) };
}

test("the meter's labels never overlap and stay on the track from 0 to 60 dB SNR", () => {
  for (let snr = 0; snr <= 60; snr += 0.25) {
    const t = placed(snr).tops;
    const at = `at ${snr} dB`;
    assert.ok(t.peak >= 0, `PEAK leaves the top ${at}`);
    assert.ok(t.peak + LABELS.peak <= t.snr + 1e-9, `PEAK overlaps SNR ${at}`);
    assert.ok(t.snr + LABELS.snr <= t.floor + 1e-9, `SNR overlaps FLOOR ${at}`);
    assert.ok(t.floor + LABELS.floor <= TRACK + 1e-9, `FLOOR leaves the bottom ${at}`);
  }
});

test("with room to spare, SNR sits centred on its band and FLOOR right under its line", () => {
  const { peakY, floorY, tops } = placed(30);
  close(tops.snr, (peakY + floorY) / 2 - LABELS.snr / 2);
  close(tops.floor, floorY);
});

test("a thin band keeps the SNR reading on it and moves PEAK and FLOOR aside", () => {
  const { peakY, floorY, tops } = placed(3);
  assert.ok(tops.snr <= floorY && tops.snr + LABELS.snr >= peakY);   // the reading covers the band
  assert.ok(tops.floor >= floorY);                                    // FLOOR only ever moves down
});

// A lesson can name its own band (data-tune-low/high on the canvas). Before polling, the panel
// turns that attribute pair into a /api/tune request; this is the one pure decision in that path
// — a complete pair becomes integer edges, anything partial or malformed yields null so no tune
// is POSTed (the sweep then stays on its default band rather than being pointed at a bad span).
test("a complete band attribute pair becomes integer tune edges", () => {
  assert.deepEqual(panel.parseTuneBand("432920000", "434920000"),
                   { low: 432920000, high: 434920000 });
});

// A bin rtl_power did not measure (its DC copy) arrives as null. The colour scale must be set by the
// measured bins alone: Math.min reads null as 0 dB, which would pin the ceiling of every row to 0.
test("a row's colour bounds come from its measured bins only", () => {
  assert.deepEqual(panel.rowBounds([-30, -10, null, -31]), { lo: -31, hi: -10 });
});

test("a row with no measured bins has no colour bounds", () => {
  assert.equal(panel.rowBounds([null, null]), null);
  assert.equal(panel.rowBounds([]), null);
});

// Red-night keeps night vision: its waterfall must be red-only, not the blue-to-red rainbow. The
// theme declares its ramp as a CSS token (--wf-ramp, a list of colours from floor to peak); a theme
// without one keeps the conventional map.
test("a theme's ramp token parses into its colour stops", () => {
  assert.deepEqual(panel.parseRamp(" #1a0000 #5c0000  #ff5050 "),
                   [[26, 0, 0], [92, 0, 0], [255, 80, 80]]);
});

test("a missing or malformed ramp token means the theme keeps the conventional map", () => {
  assert.equal(panel.parseRamp(""), null);
  assert.equal(panel.parseRamp(undefined), null);
  assert.equal(panel.parseRamp("#ff0000"), null);           // one stop is not a ramp
  assert.equal(panel.parseRamp("#ff0000 red"), null);
});

test("a ramp runs from its first stop at the floor to its last at the peak", () => {
  const stops = panel.parseRamp("#000000 #800000 #ff4040");
  assert.equal(panel.rampColour(0, stops), "rgb(0,0,0)");
  assert.equal(panel.rampColour(1, stops), "rgb(255,64,64)");
  assert.equal(panel.rampColour(0.25, stops), "rgb(64,0,0)");
  assert.equal(panel.rampColour(-3, stops), "rgb(0,0,0)");   // clamped like the default map
  assert.equal(panel.rampColour(9, stops), "rgb(255,64,64)");
});

test("a bin is painted from the theme's ramp when the theme has one", () => {
  const stops = panel.parseRamp("#000000 #ff0000");
  assert.equal(panel.binColour(-10, -30, 20, stops, "#050000"), "rgb(255,0,0)");
  assert.equal(panel.binColour(null, -30, 20, stops, "#050000"), "#050000");
});

test("an unmeasured bin is painted the empty-band colour, never a level", () => {
  // The panel never borrows a neighbour's value for a bin nobody measured: it shows the gap.
  assert.equal(panel.binColour(null, -30, 20, null, "#040806"), "#040806");
  assert.equal(panel.binColour(-30, -30, 20, null, "#040806"), panel.colour(0));
  assert.equal(panel.binColour(-10, -30, 20, null, "#040806"), panel.colour(1));
});

test("a missing or partial band pair yields null (no tune is sent)", () => {
  assert.equal(panel.parseTuneBand(null, null), null);
  assert.equal(panel.parseTuneBand("432920000", null), null);
  assert.equal(panel.parseTuneBand("", ""), null);
  assert.equal(panel.parseTuneBand("notanumber", "434920000"), null);
});

test("a band that names its bin size asks the sweep for that bin", () => {
  assert.deepEqual(panel.parseTuneBand("1089000000", "1091000000", "31250"),
                   { low: 1089000000, high: 1091000000, bin_size: 31250 });
  // No bin (or a malformed one) leaves the request to the sweep's default bin.
  assert.deepEqual(panel.parseTuneBand("1089000000", "1091000000", null),
                   { low: 1089000000, high: 1091000000 });
  assert.deepEqual(panel.parseTuneBand("1089000000", "1091000000", "wide"),
                   { low: 1089000000, high: 1091000000 });
});

// --- real tuning: a tap maps to the frequency of the bin under the finger ------------------------

test("a tap maps to the true frequency of the bin under it, across the live span", () => {
  // 256 FM bins of 78125 Hz from 88 MHz: the middle of the canvas is bin 128, at 98.0 MHz.
  assert.equal(panel.tapToHz(0.5, 88e6, 108e6, 256), 98e6);
  // The left edge is the first bin; the far right is the last bin, a step short of the high edge.
  assert.equal(panel.tapToHz(0, 88e6, 108e6, 256), 88e6);
  assert.equal(panel.tapToHz(0.9999, 88e6, 108e6, 256), 108e6 - 78125);
  // Anywhere inside a bin's pixel column is that bin.
  assert.equal(panel.tapToHz(10.6 / 256, 88e6, 108e6, 256), 88e6 + 10 * 78125);
});

test("a tap maps the span itself, not the dial +/- a fixed width", () => {
  // The old tap mapped onto dial +/- 1.3 MHz whatever the span. A 2 MHz span has its own edges.
  assert.equal(panel.tapToHz(0.25, 1089e6, 1091e6, 64), 1089.5e6);
});

test("before any row is drawn a tap falls back to the span's own edges", () => {
  assert.equal(panel.tapToHz(0.5, 88e6, 108e6, 0), 98e6);
});

test("a tap off the canvas edge is held to the span", () => {
  assert.equal(panel.tapToHz(-0.2, 88e6, 108e6, 256), 88e6);
  assert.equal(panel.tapToHz(1.3, 88e6, 108e6, 256), 108e6 - 78125);
});

test("a lesson's band is asked for by its centre and width; the console offsets it", () => {
  // The console builds the span around the centre itself (spectrum.target_span), offset so the
  // target is not lost in a hop's unmeasured centre bin, so the band is sent as centre + width.
  assert.deepEqual(panel.bandRequest({ low: 432920000, high: 434920000 }),
                   { center: 433920000, span: 2000000 });
  assert.deepEqual(panel.bandRequest({ low: 1089000000, high: 1091000000, bin_size: 31250 }),
                   { center: 1090000000, span: 2000000, bin_size: 31250 });
  assert.equal(panel.bandRequest(null), null);
});

test("the dial reads MHz to the kHz", () => {
  assert.equal(panel.formatTuneMHz(98e6), "98.000");
  assert.equal(panel.formatTuneMHz(91515625), "91.516");
});

// Synthetic 2 MHz sweep in 25 kHz bins; no captured stations or receiver data.
function stationSweep(readings, { low = 100e6, step = 25000, bins = 80, floor = -92 } = {}) {
  const dbm = Array(bins).fill(floor);
  for (const [index, level] of Object.entries(readings)) dbm[index] = level;
  return { freq_low: low, freq_high: low + bins * step, freq_step: step, dbm, floor_db: floor };
}

test("the station list keeps the three strongest peaks at their measured bin frequencies", () => {
  assert.equal(typeof panel.strongestStations, "function");
  const row = stationSweep({ 16: -68, 36: -61, 52: -73, 68: -77 });
  assert.deepStrictEqual(panel.strongestStations([row]), [
    { hz: 100900000, db: -61, overFloor: 31 },
    { hz: 100400000, db: -68, overFloor: 24 },
    { hz: 101300000, db: -73, overFloor: 19 },
  ]);
});

test("only strict peaks at least 6 dB above the floor qualify as stations", () => {
  assert.equal(typeof panel.strongestStations, "function");
  const row = stationSweep({ 12: -87, 30: -86, 47: -74, 48: -74 });
  assert.deepStrictEqual(panel.strongestStations([row]), [
    { hz: 100750000, db: -86, overFloor: 6 },
  ]);
  assert.deepStrictEqual(panel.strongestStations([stationSweep({ 12: -87 })]), []);
});

test("the stronger of peaks 150 kHz apart wins and a peak 200 kHz away stays", () => {
  assert.equal(typeof panel.strongestStations, "function");
  const row = stationSweep({ 12: -69, 18: -60, 26: -75 });
  assert.deepStrictEqual(panel.strongestStations([row]), [
    { hz: 100450000, db: -60, overFloor: 32 },
    { hz: 100650000, db: -75, overFloor: 17 },
  ]);
});

test("the station list averages levels and floors across matching sweeps", () => {
  assert.equal(typeof panel.strongestStations, "function");
  const first = stationSweep({ 16: -70, 42: -64 }, { floor: -96 });
  const newest = stationSweep({ 16: -62, 42: -84 }, { floor: -88 });
  assert.deepStrictEqual(panel.strongestStations([first, newest]), [
    { hz: 100400000, db: -66, overFloor: 26 },
    { hz: 101050000, db: -74, overFloor: 18 },
  ]);
});

test("unmeasured bins never become stations or count toward a bin's mean", () => {
  assert.equal(typeof panel.strongestStations, "function");
  const first = stationSweep({ 20: -70, 21: null, 22: -78, 50: -82 });
  const newest = stationSweep({ 20: -62, 21: null, 22: -78, 50: null });
  assert.deepStrictEqual(panel.strongestStations([first, newest]), [
    { hz: 100500000, db: -66, overFloor: 26 },
    { hz: 101250000, db: -82, overFloor: 10 },
  ]);
});

test("rows that differ in low edge, step or bin count do not belong to the newest span", () => {
  assert.equal(typeof panel.strongestStations, "function");
  const first = stationSweep({ 16: -70 });
  const newest = stationSweep({ 16: -62 });
  for (const otherSpan of [{ low: 102e6 }, { step: 50000 }, { bins: 40 }]) {
    const other = stationSweep({ 14: -20, 30: -25 }, { floor: -75, ...otherSpan });
    assert.deepStrictEqual(panel.strongestStations([first, other, newest]), [
      { hz: 100400000, db: -66, overFloor: 26 },
    ]);
  }
});

test("no spectrum rows means no stations", () => {
  assert.equal(typeof panel.strongestStations, "function");
  assert.deepStrictEqual(panel.strongestStations([]), []);
});

test("a station label uses the dial precision and rounds dB over the floor", () => {
  assert.equal(typeof panel.stationLabel, "function");
  const station = { hz: 100350000, db: -68.4, overFloor: 23.6 };
  assert.equal(panel.stationLabel(station), "100.350 MHz · +24 dB");
});

// --- the tuner coalesces taps into one /api/tune request at a time ------------------------------

function harness(t, confirmed) {
  // Drives makeTuner with node's fake clock. `send` records each request and hands back a promise
  // the test settles, standing in for the POST at the console boundary.
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const sent = [];
  const results = [];
  const pending = [];
  let resolveSend = null;
  const state = { span: confirmed };
  const tuner = panel.makeTuner({
    stepHz: 100000,
    delayMs: 400,
    confirmed: () => state.span,
    send: (req) => { sent.push(req); return new Promise((res) => { resolveSend = res; }); },
    onPending: (hz) => pending.push(hz),
    onResult: (res) => {
      results.push(res);
      if (res.ok) state.span = { low: res.low, high: res.high, binSize: res.bin_size,
                                 center: res.center };
    },
  });
  const settle = async (res) => { resolveSend(res); await new Promise((r) => setImmediate(r)); };
  return { tuner, sent, results, pending, settle, state };
}

const FM = { low: 88e6, high: 108e6, binSize: 125000 };

test("three quick + taps become one retune three steps up", (t) => {
  const h = harness(t, FM);
  h.tuner.step(1); h.tuner.step(1); h.tuner.step(1);
  t.mock.timers.tick(399);
  assert.equal(h.sent.length, 0, "sent before the taps went quiet");
  t.mock.timers.tick(1);
  assert.deepEqual(h.sent, [{ center: 98.3e6, span: 20e6, bin_size: 125000 }]);
});

test("the pending target is shown while the taps are being gathered", (t) => {
  const h = harness(t, FM);
  h.tuner.step(1); h.tuner.step(-1); h.tuner.step(-1);
  assert.deepEqual(h.pending, [98.1e6, 98e6, 97.9e6]);
});

test("a tap on the waterfall replaces any pending steps with its own frequency", (t) => {
  const h = harness(t, FM);
  h.tuner.step(1);
  h.tuner.tapTo(91515625);
  t.mock.timers.tick(400);
  assert.deepEqual(h.sent, [{ center: 91515625, span: 20e6, bin_size: 125000 }]);
});

test("taps during a request are sent after it, counted from the span it confirmed", async (t) => {
  const h = harness(t, FM);
  h.tuner.step(1);
  t.mock.timers.tick(400);
  assert.equal(h.sent.length, 1);
  h.tuner.step(1);                           // lands while the first request is in flight
  t.mock.timers.tick(400);
  assert.equal(h.sent.length, 1, "two requests in flight at once");
  await h.settle({ ok: true, low: 88.4375e6, high: 108.4375e6, bin_size: 125000,
                   center: 98.1e6 });
  t.mock.timers.tick(400);
  assert.deepEqual(h.sent[1], { center: 98.2e6, span: 20e6, bin_size: 125000 });
});

test("a refused tune is reported and the confirmed span stays put", async (t) => {
  const h = harness(t, FM);
  h.tuner.step(1);
  t.mock.timers.tick(400);
  await h.settle({ ok: false, status: 400, reason: "outside it" });
  assert.equal(h.results[0].ok, false);
  assert.deepEqual(h.state.span, FM);
  assert.equal(h.pending[h.pending.length - 1], null, "the refused target is still shown as pending");
});

test("steps count from the frequency the dial reads, not the offset span's middle", (t) => {
  const h = harness(t, { low: 88.9375e6, high: 108.9375e6, binSize: 125000, center: 98e6 });
  h.tuner.step(1);
  t.mock.timers.tick(400);
  assert.deepEqual(h.sent, [{ center: 98.1e6, span: 20e6, bin_size: 125000 }]);
});

test("the step size is read at each tap, so the rack's step key changes it", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let step = 100000;
  const sent = [];
  const tuner = panel.makeTuner({
    stepHz: () => step, delayMs: 400, confirmed: () => FM,
    send: (req) => { sent.push(req); return new Promise(() => {}); },
    onPending: () => {}, onResult: () => {},
  });
  step = 1000000;
  tuner.step(2);
  t.mock.timers.tick(400);
  assert.deepEqual(sent, [{ center: 100e6, span: 20e6, bin_size: 125000 }]);
});

test("with no confirmed span there is nothing to step from, so nothing is sent", (t) => {
  const h = harness(t, null);
  h.tuner.step(1);
  t.mock.timers.tick(400);
  assert.equal(h.sent.length, 0);
});

// --- gain (M2): a stepper over the tuner's real gain settings --------------------------------------

test("the gain ladder runs from automatic up through real R82xx tuner settings", () => {
  // Every rung is an entry in the tuner's own gain table, so rtl_power applies it as asked.
  assert.equal(panel.nextGain(null, 1), 0);                   // "from the bottom up"
  assert.equal(panel.nextGain(0, 1), 7.7);
  assert.equal(panel.nextGain(44.5, 1), 49.6);
  assert.equal(panel.nextGain(49.6, 1), 49.6);                // the top holds
  assert.equal(panel.nextGain(0, -1), null);                  // below the bottom rung is automatic
  assert.equal(panel.nextGain(null, -1), null);
});

test("a gain set off the ladder steps to the nearest rung in that direction", () => {
  assert.equal(panel.nextGain(29.7, 1), 33.8);
  assert.equal(panel.nextGain(29.7, -1), 28.0);
});

test("the gain reads as AUTO or in dB", () => {
  assert.equal(panel.formatGain(null), "AUTO");
  assert.equal(panel.formatGain(0), "0.0 dB");
  assert.equal(panel.formatGain(49.6), "49.6 dB");
});

function gainHarness(t, gain) {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const sent = [];
  const pending = [];
  let resolveSend = null;
  const state = gain === undefined ? null : { gain };
  const stepper = panel.makeGainStepper({
    delayMs: 400,
    confirmed: () => state,
    send: (g) => { sent.push(g); return new Promise((res) => { resolveSend = res; }); },
    onPending: (p) => pending.push(p),
    onResult: (res) => { if (res.set) state.gain = res.gain; },
  });
  const settle = async (res) => { resolveSend(res); await new Promise((r) => setImmediate(r)); };
  return { stepper, sent, pending, settle, state };
}

test("quick gain taps become one change, counted up the ladder from the confirmed gain", (t) => {
  const h = gainHarness(t, null);
  h.stepper.step(1); h.stepper.step(1); h.stepper.step(1);
  assert.deepEqual(h.pending.map((p) => p && p.value), [0, 7.7, 14.4]);
  t.mock.timers.tick(400);
  assert.deepEqual(h.sent, [14.4]);
});

test("stepping back down to automatic sends null, a real setting", (t) => {
  const h = gainHarness(t, 0);
  h.stepper.step(-1);
  t.mock.timers.tick(400);
  assert.deepEqual(h.sent, [null]);
});

test("a tap that would not change the gain sends nothing", (t) => {
  const h = gainHarness(t, 49.6);
  h.stepper.step(1);
  t.mock.timers.tick(400);
  assert.deepEqual(h.sent, []);
});

test("with no radio there is no gain to step from, so nothing is sent", (t) => {
  const h = gainHarness(t, undefined);
  h.stepper.step(1);
  t.mock.timers.tick(400);
  assert.deepEqual(h.sent, []);
});

test("the gain meter reads the sweep's median floor and peak, not the row minimum", () => {
  // A real FM row starts with hop-edge roll-off near -15 dB while the floor is about -9.5 dB; the
  // minimum would put FLOOR on the roll-off and overstate the SNR gap.
  const row = { floor_db: -9.5, peak_db: 20.2, dbm: [-15.3, -14.3, -9.5, 20.2, -9.4] };
  assert.deepEqual(panel.meterReading(null, row), { floor: -9.5, peak: 20.2 });
  // Eased from the previous reading so the meter does not flicker between sweeps.
  const next = panel.meterReading({ floor: -10, peak: 20 }, { floor_db: -9, peak_db: 25 });
  assert.ok(Math.abs(next.floor - -9.8) < 1e-9 && Math.abs(next.peak - 21) < 1e-9);
});

// --- a stalled sweep: the badge and the meter say so (C25) ----------------------------------------
// An rtl_power that stops sweeping without exiting still answers /api/spectrum with its kept rows,
// and the panel kept reading "live · N" over a waterfall that had stopped, beside a meter holding
// its last floor and peak. The console now says how its newest row stands (`stale`), by the rule
// the baseline panel's reading follows: "stalled" once the sweep has gone too long without a pass,
// "resuming" for the first two passes after, which carry levels from before the stall. The kept
// rows stay painted either way: they are real, and Lesson 2 compares gains on them.

const FM_BODY = { freq_low: 88e6, freq_high: 108e6, stale: null };

test("the badge reads live with the passes painted while the newest row is a reading", () => {
  assert.deepEqual(panel.sweepBadge(FM_BODY, 57),
                   { text: "live · 57", kind: "live", title: "live sweep" });
});

test("the badge drops the count before it grows into the command strip", () => {
  assert.equal(panel.sweepBadge(FM_BODY, 9999).text, "live · 9999");
  assert.deepEqual(panel.sweepBadge(FM_BODY, 10000),
                   { text: "live", kind: "live", title: "live sweep" });
});

test("before the first pass the badge reads waiting", () => {
  const badge = panel.sweepBadge(FM_BODY, 0);
  assert.deepEqual([badge.text, badge.kind], ["waiting", "sample"]);
  assert.equal(badge.title, "sweeping 88.0 MHz–108.0 MHz, waiting for the first pass");
});

test("the badge reads waiting over old rows until the current sweep has a pass", () => {
  const badge = panel.sweepBadge({ ...FM_BODY, stale: "waiting" }, 57);
  assert.deepEqual(badge, { text: "waiting", kind: "sample",
                            title: "sweeping 88.0 MHz–108.0 MHz, waiting for the first pass" });
});

test("a stalled sweep's badge reads stalled, not live, over the rows it kept", () => {
  // In the colour of a tool that stopped (a decoder's STOPPED), not of one getting going.
  const badge = panel.sweepBadge({ ...FM_BODY, stale: "stalled" }, 57);
  assert.deepEqual([badge.text, badge.kind], ["stalled", "na"]);
});

test("after a stall the badge reads resuming until the console reads a row again", () => {
  const badge = panel.sweepBadge({ ...FM_BODY, stale: "resuming" }, 58);
  assert.deepEqual([badge.text, badge.kind], ["resuming", "sample"]);
});

const ROW = (floor, peak) => ({ floor_db: floor, peak_db: peak });

test("a stalled sweep's meter drops its floor and peak and says stalled", () => {
  assert.deepEqual(panel.meterState({ floor: -9.5, peak: 20.2 }, [], "stalled"),
                   { reading: null, note: "stalled" });
});

test("the rows painted while the sweep resumes do not reach the meter", () => {
  assert.deepEqual(panel.meterState(null, [ROW(-30, 0)], "resuming"),
                   { reading: null, note: "resuming" });
});

test("a meter with no reading starts from the newest row alone, a reading again", () => {
  // The poll that brings the reading back can carry a row painted while the sweep resumed: the
  // console's rule covers only its newest row, so that is the one the meter starts from.
  assert.deepEqual(panel.meterState(null, [ROW(-30, 0), ROW(-10, 20)], null),
                   { reading: { floor: -10, peak: 20 }, note: null });
});

test("a meter with no reading and no row to read says it is waiting, not stalled", () => {
  // A gain step out of a stall restarts the sweep: nothing is stalled while the new gain's first
  // pass is on its way, and the meter has nothing to read yet.
  assert.deepEqual(panel.meterState(null, [], null), { reading: null, note: "waiting" });
});

test("a waiting sweep leaves the gain meter's reading visible between passes", () => {
  const reading = { floor: -10, peak: 20 };
  assert.deepEqual(panel.meterState(reading, [], "waiting"), { reading, note: null });
});

test("a live meter eases in each fresh row, and keeps its reading between rows", () => {
  const eased = panel.meterState({ floor: -10, peak: 20 }, [ROW(-9, 25)], null);
  assert.equal(eased.note, null);
  assert.ok(Math.abs(eased.reading.floor - -9.8) < 1e-9 && Math.abs(eased.reading.peak - 21) < 1e-9);
  assert.deepEqual(panel.meterState({ floor: -10, peak: 20 }, [], null),
                   { reading: { floor: -10, peak: 20 }, note: null });
});

// --- the Restart sweep key (C24) ------------------------------------------------------------------
// Nothing ended an rtl_power that stopped sweeping without exiting. The owner's ruling: a Restart
// sweep key, shown only while the waterfall says STALLED, and no watchdog. A press posts
// /api/spectrum/restart, which stops the stalled rtl_power; the next poll starts a new one, and the
// console reads "restarting" until that run's first row. The decisions are pure, so they are tested
// here; the click and the screen are proven by rendering.

const POLL = (stale) => ({ code: 200, body: { ...FM_BODY, stale } });

test("a restarted sweep's badge reads restarting, not live, over the rows it kept", () => {
  const badge = panel.sweepBadge({ ...FM_BODY, stale: "restarting" }, 57);
  assert.deepEqual([badge.text, badge.kind], ["restarting", "sample"]);
});

test("the Restart sweep key shows only after a poll that says stalled", () => {
  assert.deepEqual(panel.restartKey(POLL("stalled"), false), { shown: true, disabled: false });
  for (const stale of [null, "resuming", "restarting", undefined]) {
    assert.equal(panel.restartKey(POLL(stale), false).shown, false, String(stale));
  }
  // No radio, or the radio handed to another tool: a 503, whatever its body says.
  const refused = { code: 503, body: { available: false, reason: "no radio", stale: "stalled" } };
  assert.equal(panel.restartKey(refused, false).shown, false);
  assert.equal(panel.restartKey(null, false).shown, false);          // lost contact
});

test("a pressed key stays shown but cannot be pressed again until the console answers", () => {
  assert.deepEqual(panel.restartKey(POLL("stalled"), true), { shown: true, disabled: true });
});

test("after a gain step the restart key appears if waiting for the first row becomes stalled", () => {
  const poll = (stale) => ({ code: 200, body: { ...FM_BODY, gain: 29.7, stale } });
  assert.equal(panel.restartKey(poll("waiting"), false).shown, false);
  assert.equal(panel.restartKey(poll("stalled"), false).shown, true);
  assert.equal(panel.restartKey(poll("resuming"), false).shown, false);
});

test("a restarting sweep's meter drops its floor and peak", () => {
  // A guard: meterState already gives any stale state its note.
  assert.deepEqual(panel.meterState({ floor: -9.5, peak: 20.2 }, [], "restarting"),
                   { reading: null, note: "restarting" });
});

test("a second press while the first is in flight sends nothing; pending runs from press to answer",
  async () => {
    const sent = [];
    const pending = [];
    const answers = [];
    let answer = null;
    const restarter = panel.makeRestarter({
      send: () => { sent.push("POST"); return new Promise((res) => { answer = res; }); },
      onPending: (p) => pending.push(p),
      onResult: (res) => answers.push(res),
    });
    assert.equal(restarter.press(), true);
    assert.equal(restarter.press(), false);
    assert.deepEqual([sent, pending, answers], [["POST"], [true], []]);
    answer({ ok: true, status: 200, restarted: true });
    await new Promise((r) => setImmediate(r));
    assert.deepEqual(pending, [true, false]);
    assert.deepEqual(answers, [{ ok: true, status: 200, restarted: true }]);
    assert.equal(restarter.press(), true);                          // free again once answered
    assert.equal(sent.length, 2);
  });

test("a failed or lost press is said on the caption; a 200 or 409 says nothing", () => {
  assert.equal(panel.restartNote({ ok: true, status: 200 }), null);
  assert.equal(panel.restartNote({ ok: false, status: 409, reason: "the sweep is not stalled" }),
               null);
  assert.equal(panel.restartNote({ ok: false, status: 503, reason: "no RTL-SDR on the USB bus" }),
               "not restarted: no RTL-SDR on the USB bus");
  assert.equal(panel.restartNote({ ok: false, status: 0,
                                   reason: "lost contact with the console: Failed to fetch" }),
               "not restarted: lost contact with the console: Failed to fetch");
});

test("every meter note fits the meter: restarting reads '— starting —', none over 12 characters",
  () => {
    // Lesson 2's note box holds 12 characters of its 18 px mono face on one line, measured at
    // 800x480; "— restarting —" (14) wrapped onto two.
    assert.equal(panel.meterNoteText("restarting", "— no radio —"), "— starting —");
    assert.equal(panel.meterNoteText("stalled", "— no radio —"), "— stalled —");
    assert.equal(panel.meterNoteText(null, "— no radio —"), "— no radio —");
    for (const note of ["stalled", "resuming", "restarting", "waiting"]) {
      assert.ok(panel.meterNoteText(note, "").length <= 12, note);
    }
  });

test("the status SNR comes from the newest live sweep, including a measured zero", () => {
  const body = { available: true, command: "rtl_power", stale: null,
                 rows: [{ snr_db: 32.5 }, { snr_db: 0 }] };
  assert.equal(panel.liveSnr({ code: 200, body }, true), 0);
  assert.equal(panel.liveSnr({ code: 200, body }, false), null);
  for (const stale of ["waiting", "stalled", "resuming", "restarting"]) {
    assert.equal(panel.liveSnr({ code: 200, body: { ...body, stale } }, true), null);
  }
  assert.equal(panel.liveSnr({ code: 503, body }, true), null);
  assert.equal(panel.liveSnr({ code: 200, body: { ...body, command: null } }, true), null);
  assert.equal(panel.liveSnr({ code: 200, body: { ...body, rows: [] } }, true), null);
  assert.equal(panel.liveSnr(null, true), null);
});

// C81 round 4: a tune is a learner action, so it carries the action clock's stamp. The console
// refuses one sent before the newest lesson opened, and a lesson's restore skips a receiver the
// learner tuned after it.
test("a sweep tune carries the learner's action stamp beside the span", () => {
  const init = panel.tuneRequest({ center: 433920000, span: 2000000 }, { epoch: "5eed", at: 4321 });
  assert.equal(init.method, "POST");
  assert.deepEqual(JSON.parse(init.body),
                   { center: 433920000, span: 2000000, epoch: "5eed", at: 4321 });
  assert.deepEqual(JSON.parse(panel.tuneRequest({ low: 1, high: 2 }, null).body), { low: 1, high: 2 });
});

// C81 round 5 (Codex D-132 F2): the same for the sweep's tune strip and a tap on the waterfall.
test("a sweep tap carries the stamp of its tap through the debounce and a request in flight",
     async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let clockAt = 2000;
  const sent = [];
  let resolveSend = null;
  const tuner = panel.makeTuner({
    stepHz: 100000,
    delayMs: 400,
    confirmed: () => FM,
    stamp: () => ({ epoch: "5eed", at: clockAt }),
    send: (req, stamp) => { sent.push([req, stamp]); return new Promise((r) => { resolveSend = r; }); },
    onPending: () => {},
    onResult: () => {},
  });
  tuner.step(1);
  t.mock.timers.tick(400);
  clockAt = 2005;
  tuner.tapTo(433920000);              // tapped at 2,005, while the first is in flight
  clockAt = 2255;                      // a newer lesson's restore (2,105) ran meanwhile
  t.mock.timers.tick(400);
  resolveSend({ ok: false, reason: "x" });
  await new Promise((r) => setImmediate(r));
  t.mock.timers.tick(400);
  assert.deepEqual(sent.map(([, stamp]) => stamp.at), [2000, 2005]);
  assert.equal(JSON.parse(panel.tuneRequest(sent[1][0], sent[1][1]).body).at, 2005);
});

// Run the browser entry point against one instrument stage. The fixture supplies DOM, canvas, clock
// and fetch, without importing the panel's test exports or simulating any picker behavior.
class PageElement extends EventTarget {
  constructor(tag, attributes = {}) {
    super();
    this.tagName = tag.toUpperCase();
    this.attributes = new Map(Object.entries(attributes));
    this.children = [];
    this.parentElement = null;
    this.textContent = "";
    this.hidden = false;
    this.disabled = false;
    this.style = {};
    this.observers = [];
  }

  getAttribute(name) { return this.attributes.get(name) ?? null; }
  setAttribute(name, value) {
    this.attributes.set(name, String(value));
    for (const { callback, attributeFilter } of this.observers) {
      if (!attributeFilter || attributeFilter.includes(name)) {
        queueMicrotask(() => callback([{ type: "attributes", attributeName: name, target: this }]));
      }
    }
  }
  removeAttribute(name) { this.attributes.delete(name); }
  get className() { return this.getAttribute("class") || ""; }
  set className(value) { this.setAttribute("class", value); }
  get classList() {
    const names = new Set(this.className.split(/\s+/).filter(Boolean));
    const update = () => { this.className = [...names].join(" "); };
    return {
      contains: (name) => names.has(name),
      add: (name) => { names.add(name); update(); },
      remove: (name) => { names.delete(name); update(); },
      toggle: (name, force) => {
        const on = force === undefined ? !names.has(name) : !!force;
        if (on) names.add(name);
        else names.delete(name);
        update();
        return on;
      },
    };
  }
  get innerHTML() { return this.html || ""; }
  set innerHTML(value) {
    this.html = value;
    for (const child of this.children) child.parentElement = null;
    this.children = [];
    this.textContent = "";
  }
  appendChild(child) { child.parentElement = this; this.children.push(child); return child; }
  matches(selector) {
    const [, tag, cls, attr, value] = /^(\w+)?(?:\.([\w-]+))?(?:\[([\w-]+)(?:=["']([^"']*)["'])?\])?$/
      .exec(selector) || [];
    assert.ok(tag || cls || attr, `unsupported fixture selector: ${selector}`);
    return (!tag || tag.toUpperCase() === this.tagName) &&
      (!cls || this.classList.contains(cls)) &&
      (!attr || (attr === "hidden" ? this.hidden : this.attributes.has(attr))) &&
      (value === undefined || this.getAttribute(attr) === value);
  }
  closest(selector) {
    return this.matches(selector) ? this : this.parentElement?.closest(selector) || null;
  }
  querySelectorAll(selector) {
    return this.children.flatMap((child) =>
      [...(child.matches(selector) ? [child] : []), ...child.querySelectorAll(selector)]);
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
}

const waterfallSource = readFileSync(require.resolve("../sigint101/static/waterfall.js"), "utf8");
const STATION_BAND = { freq_low: 100000125, freq_high: 102000125,
                       center: 101000125, bin_size: 31250 };
const OLD_LABEL = "100.300 MHz · +62 dB";
const FRESH_LABEL = "101.325 MHz · +36 dB";
const afterPromises = () => new Promise((resolve) => setImmediate(resolve));

function pickerSweep(ts, readings, band = STATION_BAND) {
  const row = stationSweep(readings, { low: band.freq_low });
  const peak = Math.max(...row.dbm);
  return { ...row, ts: String(ts), peak_db: peak, snr_db: peak - row.floor_db,
           peak_hz: row.freq_low + row.dbm.indexOf(peak) * row.freq_step };
}

async function pickerPage(t, stageName = "try", { paired = false, withGain = false } = {}) {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const document = new PageElement("document");
  document.createElement = (tag) => new PageElement(tag);
  const add = (parent, tag, attrs) => parent.appendChild(new PageElement(tag, attrs));
  const app = add(document, "div", { class: "app", "data-theme": "dark" });
  const lesson = add(app, "div", { class: "stage",
                                 "data-prediction-committed": stageName === "observe" ? "1" : "0" });
  const stage = add(lesson, "section", { class: "stage-panel", "data-stage": stageName });
  const instrument = add(stage, "div", { class: "instrument" });
  const wrap = add(instrument, "div", { class: "waterfall-wrap",
                                        ...(paired ? { "data-rds-waterfall": "" } : {}) });
  const canvas = add(wrap, "canvas", { class: "waterfall", "data-tune": "" });
  const badge = add(wrap, "span", { class: "badge badge--sample" });
  const axis = add(wrap, "div", { class: "waterfall__axis" });
  const paint = [];
  let width = 300;
  Object.defineProperty(canvas, "width", {
    get: () => width,
    set: (value) => { width = value; paint.push("clear"); },
  });
  canvas.height = 120;
  canvas.getBoundingClientRect = () => ({ left: 0, width: 400, top: 0, height: 120 });
  canvas.getContext = () => ({
    drawImage: () => paint.push("row"),
    clearRect: () => paint.push("clear"),
    fillRect: (x, y, w, h) => {
      if (x === 0 && y === 0 && w === canvas.width && h === canvas.height) paint.push("clear");
    },
  });
  let meter = null;
  let gainValue = null;
  let gainMinus = null;
  if (withGain) {
    const meterEl = add(instrument, "aside", { "data-gain-meter": "" });
    const peak = add(meterEl, "div", { "data-gain-peak": "" });
    peak.hidden = true;
    const peakV = add(peak, "b", { "data-gain-peak-v": "" });
    const gap = add(meterEl, "div", { "data-gain-gap": "" });
    gap.hidden = true;
    const reading = add(meterEl, "div", { "data-gain-reading": "" });
    reading.hidden = true;
    const gapV = add(reading, "b", { "data-gain-gap-v": "" });
    const floor = add(meterEl, "div", { "data-gain-floor": "" });
    floor.hidden = true;
    const floorV = add(floor, "b", { "data-gain-floor-v": "" });
    const emptyNote = add(meterEl, "div", { "data-gain-empty": "" });
    emptyNote.textContent = "— checking —";
    gainValue = add(meterEl, "b", { "data-gain-value": "" });
    meter = { el: meterEl, peak, peakV, gap, reading, gapV, floor, floorV, emptyNote };
  }
  const strip = add(instrument, "div", { "data-tune-strip": "", "data-step-hz": "100000" });
  const minus = add(strip, "button", { "data-tune-step": "-1" });
  const plus = add(strip, "button", { "data-tune-step": "1" });
  const dial = add(strip, "button", { "data-stations-open": "", "aria-expanded": "false" });
  const frequency = add(dial, "span", { "data-freq": "" });
  const caption = add(dial, "span", { "data-tune-caption": "" });
  caption.textContent = "Tap: stations";
  const next = add(strip, "button", { class: "tune__next", "data-nav": "next" });
  gainMinus = withGain && add(strip, "button", { "data-gain-step": "-1" });
  const gainPlus = withGain && add(strip, "button", { "data-gain-step": "1" });
  const sheet = add(instrument, "div", { "data-stations-sheet": "" });
  sheet.hidden = true;
  const list = add(sheet, "div", { "data-stations-list": "" });
  list.hidden = true;
  const empty = add(sheet, "p", { "data-stations-empty": "" });
  empty.textContent = "No strong station in view";
  const cancel = add(sheet, "button", { "data-stations-cancel": "" });

  const requests = [];
  let now = 0;
  const context = vm.createContext({
    document, setTimeout, clearTimeout,
    MutationObserver: class {
      constructor(callback) { this.callback = callback; }
      observe(element, options) { element.observers.push({ callback: this.callback, ...options }); }
    },
    getComputedStyle: () => ({ getPropertyValue: () => "" }),
    fetch(url, options) {
      const method = options.method || "GET";
      return new Promise((resolve) => requests.push({
        url, method, body: options.body && JSON.parse(options.body),
        answer: (body, { ok = true, status = 200 } = {}) =>
          resolve({ ok, status, json: async () => structuredClone(body) }),
      }));
    },
  });
  context.window = context;
  if (withGain) {
    add(document, "meta", { name: "sigint101-clock", content: "abc12345 1000" });
    context.performance = { timeOrigin: 0, now: () => now };
    vm.runInContext(readFileSync(require.resolve("../sigint101/static/action-clock.js"), "utf8"),
                    context);
  }
  vm.runInContext(waterfallSource, context, { filename: "waterfall.js" });
  await afterPromises();

  const visible = (el) => el.closest("document") === document && !el.closest("[hidden]");
  const selectable = (el) => visible(el) && !el.disabled && !el.closest("[inert]");
  const click = (el) => {
    assert.ok(selectable(el), "cannot tap a hidden, disabled or detached control");
    el.dispatchEvent(new Event("click"));
  };
  const rows = () => sheet.querySelectorAll("button.stations__row");
  const labels = () => rows().filter(selectable).map((el) => el.textContent);
  const posts = () => requests.filter((req) => req.method === "POST")
    .map(({ url, body }) => [url, body]);
  let answeredPolls = 0;
  const pendingPoll = () => {
    const gets = requests.filter((req) => req.method === "GET");
    assert.equal(gets.length, answeredPolls + 1, "one spectrum GET must be awaiting its reply");
    assert.equal(gets[answeredPolls].url, "/api/spectrum?limit=40");
    return gets[answeredPolls];
  };
  return {
    paint, sheet, dial, empty, plus, cancel, frequency, requests, rows, labels, click, posts,
    list, minus, next, gainPlus, gainMinus, gainValue, caption, badge, axis, canvas, meter, stage,
    visible, selectable, pendingPoll,
    advance: (ms) => { now += ms; t.mock.timers.tick(ms); },
    async reply(stale, rows, band = STATION_BAND) {
      pendingPoll().answer({ ...band, available: true, gain: null, command: "rtl_power",
                             stale, rows });
      answeredPolls++;
      await afterPromises();
    },
    async poll(stale, rows, band) {
      this.advance(900);
      await this.reply(stale, rows, band);
    },
    open() {
      if (visible(sheet)) click(cancel);
      click(dial);
      assert.ok(visible(sheet), "the dial must open the station sheet");
      return labels();
    },
    async changeTheme() {
      app.setAttribute("data-theme", "red-night");
      await afterPromises();
    },
  };
}

test("the last coalesced gain tap stamps the POST at tap time", async (t) => {
  const page = await pickerPage(t, "try", { withGain: true });
  await page.reply(false, []);
  page.advance(20);
  page.click(page.gainPlus);
  page.advance(30);
  page.click(page.gainPlus);
  assert.deepStrictEqual(page.posts(), [], "quick taps stay coalesced");
  page.advance(450);
  await afterPromises();
  assert.deepStrictEqual(page.posts(), [
    ["/api/gain", { gain: 7.7, epoch: "abc12345", at: 1050 }],
  ]);
});

function assertEmptyPicker(page) {
  assert.deepStrictEqual(page.open(), [], "reopening must not offer an invalid peak");
  assert.equal(page.rows().filter(page.visible).length, 0);
  assert.ok(page.visible(page.empty));
  assert.equal(page.empty.textContent, "No strong station in view");
}

test("drawRows does not paint a recent sweep row again", () => {
  assert.equal(typeof panel.drawRows, "function", "export the sweep row identity filter");
  const first = pickerSweep(1, { 12: -30 });
  const second = pickerSweep(2, { 12: -30 });
  const seen = new Set();
  assert.deepEqual(panel.drawRows([first], seen), [first]);
  seen.add(first.ts);
  assert.deepEqual(panel.drawRows([first, second], seen), [second]);
  seen.add(second.ts);
  assert.deepEqual(panel.drawRows([first, second], seen), []);
});

test("the ordinary waterfall poll leaves the RDS waterfall to its paired display", async (t) => {
  const page = await pickerPage(t, "try", { paired: true });
  assert.deepEqual(page.requests, [], "the ordinary poll requested the paired display's SDR");
});

test("a stalled 200 invalidates an open picker without clearing or repainting history", async (t) => {
  const page = await pickerPage(t);
  const old = pickerSweep(1, { 12: -30 });
  await page.reply(null, [old]);
  assert.deepStrictEqual(page.open(), [OLD_LABEL]);
  const previouslyOffered = page.rows()[0];
  const history = [...page.paint];
  assert.ok(history.includes("row"), "the original sweep must be painted");
  await page.poll("stalled", [old]);
  assert.ok(!page.selectable(previouslyOffered) && page.labels().length === 0,
            "a stalled HTTP 200 leaves the old station button actionable");
  assert.deepStrictEqual(page.paint, history, "replaying the same timestamp must not repaint or clear");
  assertEmptyPicker(page);
  page.click(page.cancel);
  assert.ok(!page.visible(page.sheet));
  page.advance(450);
  assert.deepStrictEqual(page.posts(), [], "open and Cancel must not tune");
});

test("both resuming passes paint but cannot offer stations even without a stalled poll", async (t) => {
  const page = await pickerPage(t);
  const old = pickerSweep(1, { 12: -30 });
  await page.reply(null, [old]);
  assert.deepStrictEqual(page.open(), [OLD_LABEL]);
  const previouslyOffered = page.rows()[0];
  const history = [old];
  for (const row of [pickerSweep(2, { 22: -12 }), pickerSweep(3, { 42: -16 })]) {
    const before = page.paint.length;
    history.push(row);
    await page.poll("resuming", history);
    assert.ok(!page.selectable(previouslyOffered) && page.labels().length === 0,
              "a resuming HTTP 200 leaves the old station button actionable");
    assert.deepStrictEqual(page.paint.slice(before), ["row"], "the resuming pass must still paint");
    assertEmptyPicker(page);
  }
  page.click(page.cancel);
  page.advance(450);
  assert.deepStrictEqual(page.posts(), [], "opening and dismissing stale choices must not tune");
});

for (const stage of ["Try", "Observe"]) {
  for (const stale of ["stalled", "resuming"]) {
    test(`${stage} keeps a reopened empty station sheet open on a second ${stale} reply`, async (t) => {
      const page = await pickerPage(t, stage.toLowerCase());
      const old = pickerSweep(1, { 12: -30, 36: -50 });
      await page.reply(null, [old]);
      assert.deepStrictEqual(page.open(), [OLD_LABEL, "100.900 MHz · +42 dB"]);
      const oldButtons = page.rows();
      assert.ok(page.paint.includes("row"), "the fresh sweep must be painted");

      const replay = stale === "stalled" ? [old] : [old, pickerSweep(2, { 22: -12 })];
      await page.poll(stale, replay);
      assert.ok(oldButtons.every((button) => !page.selectable(button)),
                "the first stale reply must invalidate the old choices");
      assertEmptyPicker(page);
      assert.equal(page.dial.getAttribute("aria-expanded"), "true");
      const history = [...page.paint];

      await page.poll(stale, [...replay, pickerSweep(3, { 42: -16 })]);

      assert.strictEqual(page.sheet.hidden, false,
                         `a second ${stale} reply must not hide the reopened empty station sheet`);
      assert.equal(page.dial.getAttribute("aria-expanded"), "true");
      assert.ok(page.visible(page.empty));
      assert.equal(page.empty.textContent, "No strong station in view");
      assert.equal(page.list.querySelector("button"), null, "no station button belongs in the empty list");
      assert.ok(oldButtons.every((button) => !page.selectable(button)),
                "none of the old station choices may become selectable again");
      for (const [label, control] of [["+", page.plus], ["-", page.minus], ["Next", page.next]]) {
        assert.ok(page.selectable(control), `${label} must stay visible and enabled`);
      }
      assert.deepStrictEqual(page.paint, [...history, "row"],
                             "the new timestamp must paint without clearing or replaying history");

      assert.ok(page.selectable(page.cancel), "Cancel must stay present and enabled");
      page.click(page.cancel);
      assert.strictEqual(page.sheet.hidden, true, "Cancel must close the sheet");
      assert.equal(page.dial.getAttribute("aria-expanded"), "false");
      page.advance(450);
      assert.deepStrictEqual(page.posts(), [], "open and Cancel must not tune");
      assertEmptyPicker(page);  // A later dial tap must not offer any peak from the stale reply.
    });
  }
}

for (const alreadyPainted of [false, true]) {
  const route = alreadyPainted ? "the fresh tail painted during resuming" : "unseen retained passes";
  test(`recovery seeds only the confirmed fresh peak after ${route}`, async (t) => {
    const page = await pickerPage(t);
    const old = pickerSweep(1, { 12: -30 });
    const firstPass = pickerSweep(2, { 22: -12 });
    const secondPass = pickerSweep(3, { 42: -16 });
    const fresh = pickerSweep(4, { 53: -56 });
    const history = [old, firstPass, secondPass, fresh];
    await page.reply(null, [old]);
    assert.deepStrictEqual(page.open(), [OLD_LABEL]);
    page.click(page.cancel);
    await page.poll("stalled", [old]);
    if (alreadyPainted) {
      const before = page.paint.length;
      await page.poll("resuming", [old, firstPass]);
      // newest() sampled the second resuming pass before rows() also included the fresh tail.
      await page.poll("resuming", history);
      assert.deepStrictEqual(page.paint.slice(before), ["row", "row", "row"]);
    }
    const beforeRecovery = page.paint.length;
    await page.poll(null, history);
    assert.deepStrictEqual(page.open(), [FRESH_LABEL],
                           "recovery must offer only the confirmed fresh peak, not retained history");
    assert.deepStrictEqual(page.paint.slice(beforeRecovery),
                           alreadyPainted ? [] : ["row", "row", "row"]);

    const beforeTheme = page.paint.length;
    await page.changeTheme();
    assert.deepStrictEqual(page.paint.slice(beforeTheme), ["clear"]);
    await page.poll(null, history);
    assert.deepStrictEqual(page.paint.slice(beforeTheme + 1), ["row", "row", "row", "row"]);
    assert.deepStrictEqual(page.open(), [FRESH_LABEL], "a theme replay must not backfill the picker");

    const later = pickerSweep(5, { 53: -72, 69: -48 });
    await page.poll(null, [...history, later]);
    assert.deepStrictEqual(page.open(), ["101.325 MHz · +28 dB", "101.725 MHz · +22 dB"],
                           "only eligible sweeps should accumulate after a theme repaint");
    assert.deepStrictEqual(page.posts(), []);
    page.click(page.rows().find((row) => row.textContent === "101.325 MHz · +28 dB"));
    assert.ok(!page.visible(page.sheet), "selecting a recovered station must close the sheet");
    page.advance(450);
    assert.deepStrictEqual(page.posts(), [
      ["/api/tune", { center: 101325125, span: 2000000, bin_size: 31250 }],
    ], "one tune must use the measured bin, not the rounded label or the measured bin spacing");
  });
}

test("a tune confirmation invalidates open choices before an older spectrum reply", async (t) => {
  const page = await pickerPage(t);
  const old = pickerSweep(1, { 12: -30 });  // In both A and B, so a range check cannot reject it.
  await page.reply(null, [old]);
  const bandB = { freq_low: 100100125, freq_high: 102100125, center: 101100125, bin_size: 31250 };
  const step = ["/api/tune", { center: bandB.center, span: 2000000, bin_size: bandB.bin_size }];
  page.advance(600);
  page.click(page.plus);
  page.advance(300);
  const olderGet = page.pendingPoll();
  page.advance(150);
  assert.deepStrictEqual(page.posts(), [step], "the debounce must have sent the + POST");
  assert.deepStrictEqual(page.open(), [OLD_LABEL], "A is still confirmed while + is in flight");
  const aButton = page.rows()[0];
  const requestCount = page.requests.length;
  page.requests.find((req) => req.method === "POST").answer({
    tuned: true, low: bandB.freq_low, high: bandB.freq_high,
    center: bandB.center, bin_size: bandB.bin_size,
  });
  await afterPromises();
  assert.equal(page.frequency.getAttribute("data-tuned-hz"), String(bandB.center));
  assert.equal(page.requests.length, requestCount, "no poll ran after confirmation");
  assert.equal(page.pendingPoll(), olderGet, "the pre-confirmation GET is still in flight");
  assert.ok(!page.selectable(aButton) && page.labels().length === 0,
            "the A station button remains selectable immediately after B confirms");

  await page.reply(null, [old, pickerSweep(2, { 28: -18 })]);
  assertEmptyPicker(page);
  await page.poll("waiting", [], bandB);
  assertEmptyPicker(page);
  await page.poll(null, [pickerSweep(3, { 51: -57 }, bandB)], bandB);
  assert.deepStrictEqual(page.open(), ["101.375 MHz · +35 dB"]);
  assert.deepStrictEqual(page.posts(), [step], "no tune besides + before a valid selection");
  page.click(page.rows().find((row) => row.textContent === "101.375 MHz · +35 dB"));
  assert.ok(!page.visible(page.sheet));
  page.advance(450);
  assert.deepStrictEqual(page.posts(), [
    step, ["/api/tune", { center: 101375125, span: 2000000, bin_size: 31250 }],
  ]);
});

for (const stage of ["Try", "Observe"]) {
  for (const stale of ["stalled", "resuming"]) {
    const name = `${stage} dismisses the empty station sheet on a confirmed retune after a ${stale} reply`;
    test(name, async (t) => {
      const page = await pickerPage(t, stage.toLowerCase());
      const old = pickerSweep(1, { 12: -30 });
      await page.reply(null, [old]);
      assert.deepStrictEqual(page.open(), [OLD_LABEL]);

      const replay = stale === "stalled" ? [old] : [old, pickerSweep(2, { 22: -12 })];
      await page.poll(stale, replay);
      assertEmptyPicker(page);
      assert.equal(page.dial.getAttribute("aria-expanded"), "true");

      const bandB = { freq_low: 100100125, freq_high: 102100125, center: 101100125, bin_size: 31250 };
      page.click(page.plus);
      page.advance(450);
      assert.deepStrictEqual(page.posts(), [
        ["/api/tune", { center: bandB.center, span: 2000000, bin_size: bandB.bin_size }],
      ], "the + tap must request the shifted span");
      page.requests.find((req) => req.method === "POST").answer({
        tuned: true, low: bandB.freq_low, high: bandB.freq_high,
        center: bandB.center, bin_size: bandB.bin_size,
      });
      await afterPromises();
      assert.equal(page.frequency.getAttribute("data-tuned-hz"), String(bandB.center));

      const before = page.paint.length;
      await page.poll(null, [pickerSweep(3, { 51: -57 }, bandB)], bandB);
      assert.ok(page.paint.slice(before).includes("row"), "the fresh sweep for the retuned span must paint");
      assert.strictEqual(page.sheet.hidden, true, "a confirmed retune must hide the empty station sheet");
      assert.equal(page.dial.getAttribute("aria-expanded"), "false",
                   "a confirmed retune must mark the station dial collapsed");
    });
  }
}

test("a refused gain stands in the caption after pending ends and clears on Gain or Freq tap", async (t) => {
  const page = await pickerPage(t, "try", { withGain: true });
  await page.reply(null, [pickerSweep(1, { 12: -30 })]);
  assert.equal(page.gainValue.textContent || page.gainValue.innerHTML, "AUTO");

  // Accepted gain updates the readout and leaves the resting caption intact.
  page.click(page.gainPlus);
  page.advance(450);
  const firstGain = page.requests.filter((r) => r.url === "/api/gain")[0];
  assert.ok(firstGain, "expected first /api/gain POST");
  firstGain.answer({ set: true, gain: 0 });
  await afterPromises();
  assert.equal(page.gainValue.innerHTML, "0.0 dB");
  assert.equal(page.caption.textContent, "Tap: stations");

  // Refused gain reverts the number, puts "gain not set: <reason>" in the caption, and keeps it
  // when the pending state ends and across a subsequent spectrum poll.
  page.click(page.gainPlus);
  page.advance(450);
  const secondGain = page.requests.filter((r) => r.url === "/api/gain")[1];
  assert.ok(secondGain, "expected second /api/gain POST");
  secondGain.answer({ set: false, reason: "tuner busy" }, { ok: false, status: 503 });
  await afterPromises();
  assert.equal(page.gainValue.innerHTML, "0.0 dB");
  assert.equal(page.gainValue.classList.contains("gain-meter__value--pending"), false);
  assert.equal(page.caption.textContent, "gain not set: tuner busy");
  await page.poll(null, [pickerSweep(2, { 12: -30 })]);
  assert.equal(page.caption.textContent, "gain not set: tuner busy");

  // Next tap on Gain clears the refused-gain caption immediately.
  page.click(page.gainPlus);
  assert.equal(page.caption.textContent, "Tap: stations");
  page.advance(450);
  const thirdGain = page.requests.filter((r) => r.url === "/api/gain")[2];
  thirdGain.answer({ set: false, reason: "no radio" }, { ok: false, status: 503 });
  await afterPromises();
  assert.equal(page.caption.textContent, "gain not set: no radio");

  // Next tap on Freq also clears the refused-gain caption.
  page.click(page.plus);
  assert.ok(!page.caption.textContent.includes("gain not set"),
            `expected Freq tap to clear gain refusal, got ${page.caption.textContent}`);
});

for (const withGain of [true, false]) {
  const kind = withGain ? "gain-meter waterfall" : "plain waterfall";
  test(`confirmed retune resets view at once and ignores a late old-span reply (${kind})`, async (t) => {
    const page = await pickerPage(t, "try", { withGain });
    const oldRow = pickerSweep(1, { 12: -30 });
    await page.reply(null, [oldRow]);
    assert.ok(page.paint.includes("row"), "old span row must be painted");
    if (withGain) {
      assert.equal(page.meter.peak.hidden, false);
      assert.equal(page.meter.floor.hidden, false);
      assert.equal(page.meter.reading.hidden, false);
    }

    // Hold a pre-confirmation spectrum poll, then confirm a retune to a different span.
    const bandB = { freq_low: 102000000, freq_high: 104000000, center: 103000000, bin_size: 25000 };
    page.advance(900);
    const lateGet = page.pendingPoll();
    page.click(page.plus);
    page.advance(450);
    const beforeConfirm = page.paint.length;
    page.requests.find((r) => r.url === "/api/tune").answer({
      tuned: true, low: bandB.freq_low, high: bandB.freq_high,
      center: bandB.center, bin_size: bandB.bin_size,
    });
    await afterPromises();

    // Immediately after confirmation (before any new poll): canvas cleared, new axis, waiting
    // badge, and PEAK/FLOOR/SNR empty.
    assert.deepStrictEqual(page.paint.slice(beforeConfirm), ["clear"],
                           "confirmed retune must clear old rows at once");
    assert.deepStrictEqual(
      page.axis.children.map((el) => el.textContent),
      ["102.0 MHz", "103.0 MHz", "104.0 MHz"],
      "axis must switch to the confirmed span at once",
    );
    assert.equal(page.badge.textContent, "waiting");
    if (withGain) {
      assert.equal(page.meter.peak.hidden, true);
      assert.equal(page.meter.floor.hidden, true);
      assert.equal(page.meter.reading.hidden, true);
      assert.equal(page.meter.emptyNote.hidden, false);
      assert.ok(page.meter.emptyNote.textContent.includes("waiting"));
    }

    // A late spectrum reply for the old span draws nothing and leaves badge/axis/meter untouched.
    const afterConfirm = page.paint.length;
    assert.equal(page.pendingPoll(), lateGet);
    await page.reply(null, [oldRow, pickerSweep(2, { 28: -20 })], STATION_BAND);
    assert.deepStrictEqual(page.paint.slice(afterConfirm), [],
                           "late reply for the old span must draw nothing");
    assert.deepStrictEqual(page.axis.children.map((el) => el.textContent),
                           ["102.0 MHz", "103.0 MHz", "104.0 MHz"]);
    assert.equal(page.badge.textContent, "waiting");
    if (withGain) {
      assert.equal(page.meter.peak.hidden, true);
      assert.equal(page.meter.floor.hidden, true);
      assert.equal(page.meter.reading.hidden, true);
    }

    // Tapping the empty waterfall counts by the confirmed new span (25% across 102..104 = 102.5 MHz).
    const tapEvent = new Event("click");
    tapEvent.clientX = 100; // 100 / 400 = 0.25
    page.canvas.dispatchEvent(tapEvent);
    page.advance(450);
    const tunePosts = page.posts().filter(([url]) => url === "/api/tune");
    assert.equal(tunePosts[1][1].center, 102500000,
                 "tap on empty waterfall must count by the confirmed span");
  });
}

// Multi-screen controls lesson fixture matching console.html: a demo picture screen (read-only
// waterfall + read-only gain meter) followed by try and observe controls screens (each with
// .controls-row > .tune[data-tune-strip] + interactive gain meter + [data-stations-sheet] inside
// .instrument, and a sibling footer.stage-foot[data-tune-strip] carrying [data-tune-caption]).
async function controlsLessonPage(t, { withNav = false } = {}) {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const document = new PageElement("document");
  document.createElement = (tag) => new PageElement(tag);
  const add = (parent, tag, attrs) => parent.appendChild(new PageElement(tag, attrs));
  const app = add(document, "div", { class: "app", "data-theme": "dark" });
  const rail = add(app, "div", { class: "rail" });
  const stage = add(app, "div", {
    class: "stage",
    "data-lesson-id": "2",
    "data-reached": "0",
    "data-predict-index": "9",
    "data-prediction-committed": "1",
    "data-reveal-exposed": "1",
  });
  for (const name of ["demo", "try", "observe"]) {
    add(rail, "li", { class: "rail-pip", "data-stage": name });
  }

  function makeCanvas(wrap, interactive) {
    const canvas = add(wrap, "canvas", {
      class: "waterfall", ...(interactive ? { "data-tune": "" } : {}),
    });
    let width = 300;
    Object.defineProperty(canvas, "width", { get: () => width, set: (v) => { width = v; } });
    canvas.height = 120;
    canvas.getBoundingClientRect = () => ({ left: 0, width: 400, top: 0, height: 120 });
    canvas.getContext = () => ({
      drawImage: () => {}, clearRect: () => {}, fillRect: () => {},
    });
    return canvas;
  }

  function makeMeter(parent, interactive) {
    const meterEl = add(parent, "aside", { class: "gain-meter", "data-gain-meter": "" });
    const peak = add(meterEl, "div", { "data-gain-peak": "" });
    peak.hidden = true;
    const peakV = add(peak, "b", { "data-gain-peak-v": "" });
    const gap = add(meterEl, "div", { "data-gain-gap": "" });
    gap.hidden = true;
    const reading = add(meterEl, "div", { "data-gain-reading": "" });
    reading.hidden = true;
    const gapV = add(reading, "b", { "data-gain-gap-v": "" });
    const floor = add(meterEl, "div", { "data-gain-floor": "" });
    floor.hidden = true;
    const floorV = add(floor, "b", { "data-gain-floor-v": "" });
    const emptyNote = add(meterEl, "div", { "data-gain-empty": "" });
    emptyNote.textContent = "— checking —";
    const gainValue = add(meterEl, "b", { "data-gain-value": "" });
    gainValue.innerHTML = "&mdash;";
    const gainMinus = interactive && add(meterEl, "button", { "data-gain-step": "-1" });
    const gainPlus = interactive && add(meterEl, "button", { "data-gain-step": "1" });
    return {
      el: meterEl, peak, peakV, gap, reading, gapV, floor, floorV, emptyNote,
      gainValue, gainMinus, gainPlus,
    };
  }

  function makePictureScreen(stageName, screenNum, cueText, initiallyOpen) {
    const sec = add(stage, "section", {
      class: "stage-panel stage-panel--instrument stage-panel--demo-waterfall",
      "data-stage": stageName, "data-screen": String(screenNum), "data-screen-kind": "instrument",
    });
    sec.hidden = !initiallyOpen;
    const instrument = add(sec, "div", { class: "instrument" });
    const row = add(instrument, "div", { class: "instrument__row" });
    const wrap = add(row, "div", { class: "waterfall-wrap" });
    const canvas = makeCanvas(wrap, false);
    const badge = add(wrap, "span", { class: "badge badge--sample" });
    const restart = add(wrap, "button", { class: "btn waterfall__restart", "data-wf-restart": "" });
    restart.hidden = true;
    const axis = add(wrap, "div", { class: "waterfall__axis" });
    const meter = makeMeter(row, false);
    const foot = add(sec, "footer", {
      class: "stage-foot", "data-tune-strip": "", "data-step-hz": "100000",
    });
    const prev = add(foot, "button", { "data-nav": "prev" });
    const caption = add(foot, "p", { class: "stage-foot__cue", "data-tune-caption": "" });
    caption.textContent = cueText;
    const next = add(foot, "button", { class: "tune__next", "data-nav": "next" });
    return { sec, instrument, wrap, canvas, badge, restart, axis, meter, foot, prev, caption, next };
  }

  function makeControlsScreen(stageName, screenNum, cueText, initiallyOpen) {
    const sec = add(stage, "section", {
      class: "stage-panel stage-panel--instrument stage-panel--controls stage-panel--controls-panel",
      "data-stage": stageName, "data-screen": String(screenNum), "data-screen-kind": "instrument",
    });
    sec.hidden = !initiallyOpen;
    const instrument = add(sec, "div", { class: "instrument" });
    const row = add(instrument, "div", { class: "instrument__row" });
    const wrap = add(row, "div", { class: "waterfall-wrap" });
    const canvas = makeCanvas(wrap, true);
    const badge = add(wrap, "span", { class: "badge badge--sample" });
    const restart = add(wrap, "button", { class: "btn waterfall__restart", "data-wf-restart": "" });
    restart.hidden = true;
    const axis = add(wrap, "div", { class: "waterfall__axis" });
    const controlsRow = add(instrument, "div", { class: "controls-row" });
    const tune = add(controlsRow, "div", {
      class: "tune", "data-tune-strip": "", "data-step-hz": "100000",
    });
    const minus = add(tune, "button", { "data-tune-step": "-1" });
    const dial = add(tune, "button", { "data-stations-open": "", "aria-expanded": "false" });
    const freq = add(dial, "span", { "data-freq": "" });
    const plus = add(tune, "button", { "data-tune-step": "1" });
    const meter = makeMeter(controlsRow, true);
    const sheet = add(instrument, "div", { class: "stations", "data-stations-sheet": "" });
    sheet.hidden = true;
    const list = add(sheet, "div", { "data-stations-list": "" });
    list.hidden = true;
    const empty = add(sheet, "p", { "data-stations-empty": "" });
    empty.textContent = "No strong station in view";
    const cancel = add(sheet, "button", { "data-stations-cancel": "" });
    const foot = add(sec, "footer", {
      class: "stage-foot", "data-tune-strip": "", "data-step-hz": "100000",
    });
    const prev = add(foot, "button", { "data-nav": "prev" });
    const caption = add(foot, "p", { class: "stage-foot__cue", "data-tune-caption": "" });
    caption.textContent = cueText;
    const next = add(foot, "button", { class: "tune__next", "data-nav": "next" });
    return {
      sec, instrument, wrap, canvas, badge, restart, axis, controlsRow, tune, minus, dial, freq,
      plus, meter, sheet, list, empty, cancel, foot, prev, caption, next,
    };
  }

  const demoPic = makePictureScreen("demo", 1, "Watch the gap.", false);
  const tryCtrl = makeControlsScreen("try", 2, "Move gain and watch SNR.", true);
  const obsCtrl = makeControlsScreen("observe", 3, "Check your call.", false);

  const requests = [];
  const snrUpdates = [];
  const context = vm.createContext({
    document, setTimeout, clearTimeout,
    StatusBar: { setSnr: (value) => snrUpdates.push(value) },
    MutationObserver: class {
      constructor(callback) { this.callback = callback; }
      observe(element, options) { element.observers.push({ callback: this.callback, ...options }); }
    },
    getComputedStyle: () => ({ getPropertyValue: () => "" }),
    fetch(url, options = {}) {
      const method = options.method || "GET";
      if (url.startsWith("/api/opened") || url.startsWith("/api/stage")) {
        return Promise.resolve({ ok: true, status: 200, json: async () => ({ ok: true }) });
      }
      return new Promise((resolve) => requests.push({
        url, method, body: options.body && JSON.parse(options.body),
        answer: (body, { ok = true, status = 200 } = {}) =>
          resolve({ ok, status, json: async () => structuredClone(body) }),
      }));
    },
  });
  context.window = context;
  if (withNav) {
    const navSource = readFileSync(require.resolve("../sigint101/static/lesson-nav.js"), "utf8");
    vm.runInContext(navSource, context, { filename: "lesson-nav.js" });
  }
  vm.runInContext(waterfallSource, context, { filename: "waterfall.js" });
  await afterPromises();

  let answeredPolls = 0;
  const pendingPoll = () => {
    const gets = requests.filter((req) => req.method === "GET");
    assert.equal(gets.length, answeredPolls + 1, "one spectrum GET must be awaiting its reply");
    return gets[answeredPolls];
  };
  return {
    demoPic, tryCtrl, obsCtrl, requests, snrUpdates,
    click: (el) => el.dispatchEvent(new Event("click")),
    advance: (ms) => t.mock.timers.tick(ms),
    async reply(stale, rows, { band = STATION_BAND, gain = null } = {}) {
      pendingPoll().answer({
        ...band, available: true, gain, command: "rtl_power", stale, rows,
      });
      answeredPolls++;
      await afterPromises();
    },
    async poll(stale, rows, opts) {
      this.advance(900);
      await this.reply(stale, rows, opts);
    },
  };
}

test("gain and frequency pressed on one controls screen read the same on the next screens", async (t) => {
  const page = await controlsLessonPage(t);
  await page.reply(null, [pickerSweep(1, { 12: -30 })], { gain: 7.7 });
  for (const el of [page.demoPic.meter.gainValue, page.tryCtrl.meter.gainValue,
                    page.obsCtrl.meter.gainValue]) {
    assert.equal(el.innerHTML, "7.7 dB");
  }

  // Press Gain + on try controls; before any later poll, all three screens update.
  page.click(page.tryCtrl.meter.gainPlus);
  page.advance(450);
  const gainReq = page.requests.find((r) => r.url === "/api/gain");
  assert.ok(gainReq, "expected /api/gain POST");
  assert.deepStrictEqual(gainReq.body, { gain: 14.4 });
  gainReq.answer({ set: true, gain: 14.4 });
  await afterPromises();
  for (const el of [page.demoPic.meter.gainValue, page.tryCtrl.meter.gainValue,
                    page.obsCtrl.meter.gainValue]) {
    assert.equal(el.innerHTML, "14.4 dB");
  }

  // Tune + on try controls; observe controls reads the same confirmed frequency.
  page.click(page.tryCtrl.plus);
  page.advance(450);
  const tuneReq = page.requests.find((r) => r.url === "/api/tune");
  assert.ok(tuneReq, "expected /api/tune POST");
  tuneReq.answer({
    tuned: true, low: 100100125, high: 102100125, center: 101100125, bin_size: 31250,
  });
  await afterPromises();
  assert.equal(page.tryCtrl.freq.getAttribute("data-tuned-hz"), "101100125");
  assert.equal(page.obsCtrl.freq.getAttribute("data-tuned-hz"), "101100125");
  assert.equal(page.tryCtrl.freq.innerHTML, page.obsCtrl.freq.innerHTML);
});

test("a pending tune, refused tune and refused restart are said on the controls screen that was tapped", async (t) => {
  const page = await controlsLessonPage(t);
  await page.reply(null, [pickerSweep(1, { 12: -30 })]);
  assert.equal(page.tryCtrl.caption.textContent, "Move gain and watch SNR.");

  // Pending tune is said on the tapped controls screen's footer caption.
  page.click(page.tryCtrl.plus);
  assert.match(page.tryCtrl.caption.textContent, /^tuning to 101\.100 MHz/);
  page.advance(450);

  // Refused tune is said on the tapped controls screen's footer caption.
  const tuneReq = page.requests.find((r) => r.url === "/api/tune");
  assert.ok(tuneReq, "expected /api/tune POST");
  tuneReq.answer({ ok: false, reason: "outside band" }, { ok: false, status: 400 });
  await afterPromises();
  assert.equal(page.tryCtrl.caption.textContent, "not tuned: outside band");

  // Refused restart is said on the tapped controls screen's footer caption.
  await page.poll("stalled", [pickerSweep(1, { 12: -30 })]);
  assert.equal(page.tryCtrl.restart.hidden, false, "Restart sweep must appear on stalled sweep");
  page.click(page.tryCtrl.restart);
  const restartReq = page.requests.find((r) => r.url === "/api/spectrum/restart");
  assert.ok(restartReq, "expected /api/spectrum/restart POST");
  restartReq.answer({ restarted: false, reason: "no radio" }, { ok: false, status: 503 });
  await afterPromises();
  assert.equal(page.tryCtrl.caption.textContent, "not restarted: no radio");
});

test("the stations sheet opens over the controls screen and closes when the learner steps away", async (t) => {
  const page = await controlsLessonPage(t, { withNav: true });
  await page.reply(null, [pickerSweep(1, { 12: -30 })]);

  // Open on try controls screen.
  page.click(page.tryCtrl.dial);
  assert.equal(page.tryCtrl.sheet.hidden, false);
  assert.equal(page.tryCtrl.dial.getAttribute("aria-expanded"), "true");
  assert.deepStrictEqual(
    page.tryCtrl.sheet.querySelectorAll("button.stations__row").map((b) => b.textContent),
    [OLD_LABEL],
  );

  // Step forward to observe controls: sheet closes and aria-expanded resets.
  page.click(page.tryCtrl.next);
  assert.equal(page.obsCtrl.sec.hidden, false);
  assert.equal(page.tryCtrl.sec.hidden, true);
  assert.equal(page.tryCtrl.sheet.hidden, true);
  assert.equal(page.tryCtrl.dial.getAttribute("aria-expanded"), "false");

  // Step back, reopen, and step back to demo picture: sheet closes too.
  page.click(page.obsCtrl.prev);
  assert.equal(page.tryCtrl.sec.hidden, false);
  page.click(page.tryCtrl.dial);
  assert.equal(page.tryCtrl.sheet.hidden, false);
  page.click(page.tryCtrl.prev);
  assert.equal(page.demoPic.sec.hidden, false);
  assert.equal(page.tryCtrl.sheet.hidden, true);
  assert.equal(page.tryCtrl.dial.getAttribute("aria-expanded"), "false");
});

test("shown SNR equals shown PEAK minus shown FLOOR on the meter and in the status bar alike", async (t) => {
  // 16.36 -> 16.4, -11.86 -> -11.9, raw diff 28.22 -> 28.2, shown diff 16.4 - (-11.9) = 28.3.
  assert.equal(panel.gainMeterGeometry(-11.86, 16.36).gapDb, 28.3);
  // 16.44 -> 16.4, -11.94 -> -11.9, raw diff 28.38 -> 28.4, shown diff 16.4 - (-11.9) = 28.3.
  assert.equal(panel.gainMeterGeometry(-11.94, 16.44).gapDb, 28.3);

  const pollFor = (floor_db, peak_db) => ({
    code: 200,
    body: {
      available: true, command: "rtl_power", stale: null,
      rows: [{ floor_db, peak_db, snr_db: peak_db - floor_db }],
    },
  });
  assert.equal(panel.liveSnr(pollFor(-11.86, 16.36), true), 28.3);
  assert.equal(panel.liveSnr(pollFor(-11.94, 16.44), true), 28.3);
  // After a gain tap the sweep waits for its first pass: the bar keeps what the meter keeps.
  const waiting = pollFor(-11.86, 16.36);
  waiting.body.stale = "waiting";
  assert.equal(panel.liveSnr(waiting, true, { floor: -11.86, peak: 16.36 }), 28.3);
  assert.equal(panel.liveSnr(waiting, true, null), null);
  waiting.body.stale = "stalled";
  assert.equal(panel.liveSnr(waiting, true, { floor: -11.86, peak: 16.36 }), null);

  // Live page with a gain meter: both the first sweep and an eased second sweep show the same
  // PEAK - FLOOR on the meter and in the status bar.
  const page = await controlsLessonPage(t);
  const row1 = {
    ...STATION_BAND, freq_step: 25000, ts: "1", dbm: [-11.86, 16.36],
    floor_db: -11.86, peak_db: 16.36, snr_db: 28.22,
  };
  await page.reply(null, [row1]);
  assert.equal(page.tryCtrl.meter.peakV.textContent, "16.4 dB");
  assert.equal(page.tryCtrl.meter.floorV.textContent, "-11.9 dB");
  assert.equal(page.tryCtrl.meter.gapV.textContent, "28.3 dB");
  assert.equal(page.snrUpdates[page.snrUpdates.length - 1], 28.3);

  // Second sweep eases peak to 16.36*0.8 + 16.86*0.2 = 16.46 -> 16.5; floor stays -11.86 -> -11.9;
  // shown SNR is 16.5 - (-11.9) = 28.4 on both meter and bar (raw row2 snr_db is 28.72).
  const row2 = {
    ...STATION_BAND, freq_step: 25000, ts: "2", dbm: [-11.86, 16.86],
    floor_db: -11.86, peak_db: 16.86, snr_db: 28.72,
  };
  await page.poll(null, [row1, row2]);
  assert.equal(page.tryCtrl.meter.peakV.textContent, "16.5 dB");
  assert.equal(page.tryCtrl.meter.floorV.textContent, "-11.9 dB");
  assert.equal(page.tryCtrl.meter.gapV.textContent, "28.4 dB");
  assert.equal(page.snrUpdates[page.snrUpdates.length - 1], 28.4);
});
