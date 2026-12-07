// ABOUTME: Tests the waterfall panel's pure scalers — the dB→colour map and the unit formatters.
// ABOUTME: Uses node's built-in runner; the canvas drawing is deliberately not exercised here.

// The waterfall's colour is the whole point of the panel: a bin's dB level, normalised to 0..1
// against the smoothed floor/ceiling, becomes a pixel colour. That mapping is pure arithmetic, so
// it is tested directly rather than by reading pixels back off a canvas double — a canvas double
// would mostly test the double. The unit formatters (Hz→MHz, dB) are the other pure decisions the
// panel makes about what a learner is shown.

const test = require("node:test");
const assert = require("node:assert");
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
