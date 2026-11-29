# ABOUTME: Checks every single-channel decoder rack screen at 800x480 across all three themes.
# ABOUTME: Verifies default and out-of-usual-band warning captions fit beside Replay and pager text.

import json
import sys
from pathlib import Path

from render_logbook import THEMES, load_page, verdict
from render_scroll import connect, leave_page

RENDER_CHECK = {
    "name": "decoder_tune",
    "pages": (
        "/operate/ism",
        "/operate/aprs",
        "/operate/pager",
        "/operate/acars",
        "/operate/rds",
        "/operate/dmr",
        "/operate/sstv",
    ),
    "scratch": False,
    "order": 135,
}

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from sigint101.operate import decoder_band_note, instrument  # noqa: E402
from sigint101.spectrum import TUNER_MAX_HZ  # noqa: E402

DECODERS = ("ism", "aprs", "pager", "acars", "rds", "dmr", "sstv")

MEASURE = r"""
function measureDecoder(expectedTheme, key, warnNote, maxDial) {
  const app = document.querySelector('.app');
  const back = document.querySelector('.btn-back');
  const strip = document.querySelector('[data-decoder-tune]');
  const dial = strip?.querySelector('.tune__dial');
  const freq = strip?.querySelector('[data-decoder-freq]');
  const caption = strip?.querySelector('[data-tune-caption]');
  const log = document.querySelector('[data-rack-log]');
  if (!app || !back || !strip || !dial || !freq || !caption || !log) return null;

  const within = (el) => {
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && r.left >= 0 && r.top >= 0 &&
           r.right <= innerWidth && r.bottom <= innerHeight;
  };
  const unclipped = (el) => (
    within(el) && el.scrollWidth <= el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1
  );
  const luminance = (rgb) => {
    const channels = rgb.match(/[\d.]+/g).slice(0, 3).map(Number).map(v => {
      const s = v / 255;
      return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
    });
    return channels[0] * 0.2126 + channels[1] * 0.7152 + channels[2] * 0.0722;
  };
  const contrast = (ink, paper) => {
    const levels = [luminance(ink), luminance(paper)].sort((a, b) => b - a);
    return (levels[0] + 0.05) / (levels[1] + 0.05);
  };
  const snapshot = () => {
    const buttons = [...strip.querySelectorAll('button')].filter(
      b => b.getClientRects().length && getComputedStyle(b).display !== 'none'
    );
    const replay = strip.querySelector('[data-replay-toggle]');
    return {
      doc: [document.documentElement.scrollWidth, document.documentElement.scrollHeight],
      back: within(back) && back.getBoundingClientRect().height >= 72,
      buttons: buttons.length >= (key === 'ism' ? 4 : 3) && buttons.every(
        b => within(b) && b.getBoundingClientRect().height >= 72
      ),
      replay: key !== 'ism' || (!!replay && within(replay)),
      dialFits: within(dial) && unclipped(freq),
      captionFits: unclipped(caption),
      captionText: caption.textContent.trim(),
      logFits: within(log),
      warnContrast: contrast(
        getComputedStyle(caption).color,
        getComputedStyle(dial).backgroundColor,
      ),
    };
  };

  const normal = snapshot();

  // Measure the longest out-of-usual-band warning caption beside the widest 4-digit MHz dial.
  const savedFreq = freq.innerHTML;
  const savedCaption = caption.textContent;
  const hadWarn = caption.classList.contains('tune__caption--warn');
  freq.innerHTML = maxDial + '<span>MHz</span>';
  caption.textContent = key === 'pager'
    ? 'framing only · text withheld · ' + warnNote
    : warnNote;
  caption.classList.add('tune__caption--warn');
  const warned = snapshot();
  freq.innerHTML = savedFreq;
  caption.textContent = savedCaption;
  caption.classList.toggle('tune__caption--warn', hadWarn);

  return {
    theme: app.dataset.theme,
    key,
    normal,
    warned,
  };
}
"""


def _state_ok(state):
    return (
        isinstance(state, dict)
        and state.get("doc") == [800, 480]
        and state.get("back") is True
        and state.get("buttons") is True
        and state.get("replay") is True
        and state.get("dialFits") is True
        and state.get("captionFits") is True
        and state.get("logFits") is True
    )


def main(console):
    browser = connect()
    try:
        browser.call("Page.enable")
        browser.call("Emulation.setDeviceMetricsOverride",
                     {"width": 800, "height": 480, "deviceScaleFactor": 1, "mobile": False})
        load_page(browser, f"{console}/operate/ism")
        failed = False
        for theme in THEMES:
            browser.ev(f"localStorage.setItem('sigint101.theme', {json.dumps(theme)})")
            for key in DECODERS:
                inst = instrument(key)
                _, note = decoder_band_note(inst, TUNER_MAX_HZ)
                max_dial = (f"{TUNER_MAX_HZ / 1e6:.4f}" if key == "pager"
                            else f"{TUNER_MAX_HZ / 1e6:.3f}")
                load_page(browser, f"{console}/operate/{key}")
                result = browser.ev(
                    f"{MEASURE}\nmeasureDecoder({json.dumps(theme)}, {json.dumps(key)}, "
                    f"{json.dumps(note)}, {json.dumps(max_dial)})"
                ) or {}
                normal = result.get("normal") or {}
                warned = result.get("warned") or {}
                warn_text = warned.get("captionText", "")
                ok = (
                    result.get("theme") == theme
                    and _state_ok(normal)
                    and _state_ok(warned)
                    and warned.get("warnContrast", 0) >= 4.5
                    and (key != "pager" or "framing only · text withheld" in warn_text)
                    and (note or "") in warn_text
                )
                failed |= verdict(ok, f"decoder-tune {key} {theme}", result)
        return int(failed)
    finally:
        leave_page(browser)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
