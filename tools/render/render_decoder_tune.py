# ABOUTME: Checks every single-channel decoder rack screen at 800x480 across all three themes.
# ABOUTME: Verifies normal, warned, pending, and refusal captions plus 100 MHz step fit cleanly.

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

# The decoder list/panel above the tune strip must keep a usable visible height even when a
# hardware-edge refusal plus out-of-usual-band note wraps across several lines.
MIN_PANEL_HEIGHT = 120

MEASURE = r"""
function measureDecoder(expectedTheme, key, warnNote, maxDial, refusalText) {
  const app = document.querySelector('.app');
  const back = document.querySelector('.btn-back');
  const panel = document.querySelector('.rack__panel');
  const strip = document.querySelector('[data-decoder-tune]');
  const dial = strip?.querySelector('.tune__dial');
  const freq = strip?.querySelector('[data-decoder-freq]');
  const caption = strip?.querySelector('[data-tune-caption]');
  const stepBtn = strip?.querySelector('[data-step-cycle]');
  const stepLabel = stepBtn?.querySelector('[data-step-label]');
  const log = document.querySelector('[data-rack-log]');
  if (!app || !back || !panel || !strip || !dial || !freq || !caption
      || !stepBtn || !stepLabel || !log) {
    return null;
  }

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
    const capStyle = getComputedStyle(caption);
    return {
      doc: [document.documentElement.scrollWidth, document.documentElement.scrollHeight],
      back: within(back) && back.getBoundingClientRect().height >= 72,
      buttons: buttons.length >= (key === 'ism' ? 4 : 3) && buttons.every(
        b => within(b) && b.getBoundingClientRect().height >= 72
      ),
      replay: key !== 'ism' || (!!replay && within(replay)),
      dialFits: within(dial) && unclipped(freq),
      captionFits: unclipped(caption),
      stepFits: within(stepBtn) && unclipped(stepLabel),
      captionText: caption.textContent.trim(),
      logFits: within(log),
      panelHeight: Math.round(panel.getBoundingClientRect().height),
      warnContrast: contrast(capStyle.color, getComputedStyle(dial).backgroundColor),
      captionFontWeight: parseInt(capStyle.fontWeight, 10) || 400,
      captionUnderline: capStyle.textDecorationLine.includes('underline'),
      captionUnderlineStyle: capStyle.textDecorationStyle,
    };
  };

  const normal = snapshot();

  const savedFreq = freq.innerHTML;
  const savedPending = freq.classList.contains('tune__freq--pending');
  const savedCaption = caption.textContent;
  const hadWarn = caption.classList.contains('tune__caption--warn');
  const savedStep = stepLabel.textContent;

  // Measure the longest out-of-usual-band warning caption beside the widest dial and 100 MHz step.
  freq.innerHTML = maxDial + '<span>MHz</span>';
  freq.classList.remove('tune__freq--pending');
  stepLabel.textContent = '100 MHz';
  caption.textContent = key === 'pager'
    ? 'framing only · text withheld · ' + warnNote
    : warnNote;
  caption.classList.add('tune__caption--warn');
  const warned = snapshot();

  // Measure the pending caption while stepping across the widest frequency.
  freq.classList.add('tune__freq--pending');
  caption.textContent = 'tuning to ' + maxDial + ' MHz…';
  caption.classList.remove('tune__caption--warn');
  const pending = snapshot();

  // Measure the longest hardware-edge refusal with the active out-of-usual-band warning appended.
  freq.classList.remove('tune__freq--pending');
  caption.textContent = refusalText;
  caption.classList.add('tune__caption--warn');
  const refused = snapshot();

  freq.innerHTML = savedFreq;
  freq.classList.toggle('tune__freq--pending', savedPending);
  caption.textContent = savedCaption;
  caption.classList.toggle('tune__caption--warn', hadWarn);
  stepLabel.textContent = savedStep;

  return {
    theme: app.dataset.theme,
    key,
    normal,
    warned,
    pending,
    refused,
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
        and state.get("stepFits") is True
        and state.get("logFits") is True
        and state.get("panelHeight", 0) >= MIN_PANEL_HEIGHT
    )


def _warn_distinct(normal, warned):
    """Verify the warning caption has a non-hue cue distinct from normal (needed in red-night)."""
    if not isinstance(normal, dict) or not isinstance(warned, dict):
        return False
    return (
        warned.get("captionFontWeight", 400) >= 700
        and warned.get("captionFontWeight", 400) > normal.get("captionFontWeight", 400)
        and warned.get("captionUnderline") is True
        and warned.get("captionUnderlineStyle") == "dashed"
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
                refusal_text = (
                    f"not tuned: {inst.label} tunes 24-1766 MHz (the RTL-SDR tuner range); "
                    f"1866.0000 MHz is outside it · {note}"
                )
                load_page(browser, f"{console}/operate/{key}")
                result = browser.ev(
                    f"{MEASURE}\nmeasureDecoder({json.dumps(theme)}, {json.dumps(key)}, "
                    f"{json.dumps(note)}, {json.dumps(max_dial)}, {json.dumps(refusal_text)})"
                ) or {}
                normal = result.get("normal") or {}
                warned = result.get("warned") or {}
                pending = result.get("pending") or {}
                refused = result.get("refused") or {}
                warn_text = warned.get("captionText", "")
                pending_text = pending.get("captionText", "")
                refused_text = refused.get("captionText", "")
                ok = (
                    result.get("theme") == theme
                    and _state_ok(normal)
                    and _state_ok(warned)
                    and _state_ok(pending)
                    and _state_ok(refused)
                    and warned.get("warnContrast", 0) >= 4.5
                    and refused.get("warnContrast", 0) >= 4.5
                    and _warn_distinct(normal, warned)
                    and _warn_distinct(normal, refused)
                    and (key != "pager" or "framing only · text withheld" in warn_text)
                    and (note or "") in warn_text
                    and f"tuning to {max_dial} MHz" in pending_text
                    and "not tuned:" in refused_text
                    and (note or "") in refused_text
                )
                failed |= verdict(ok, f"decoder-tune {key} {theme}", result)
        return int(failed)
    finally:
        leave_page(browser)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
