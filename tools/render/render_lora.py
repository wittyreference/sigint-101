# ABOUTME: Checks the LoRa rack and Lesson 28's Predict and Try at 800x480.
# ABOUTME: Measures controls and radio readouts in each theme through the read-only render proxy.

import json
import sys

from render_logbook import THEMES, load_page, verdict
from render_scroll import connect, leave_page

RENDER_CHECK = {
    "name": "lora",
    "pages": ("/operate/lora", "/lesson/28"),
    "scratch": False,
    "order": 50,
}

REFUSAL = (
    "no LoRa radio — meshtasticd is not reachable at localhost:4403 "
    "([Errno 111] Connection refused)"
)

MEASURE = r"""
function viewport() {
  return {
    theme: document.querySelector('.app')?.dataset.theme,
    doc: [document.documentElement.scrollWidth, document.documentElement.scrollHeight],
  };
}

function visible(el) {
  if (!el) return false;
  const r = el.getBoundingClientRect();
  return r.width > 0 && r.height > 0 && r.left >= 0 && r.top >= 0 &&
    r.right <= innerWidth && r.bottom <= innerHeight &&
    el.scrollWidth <= el.clientWidth + 1 && el.scrollHeight <= el.clientHeight + 1;
}

function hit(el, minHeight = 64, minWidth = minHeight) {
  if (!visible(el)) return false;
  const r = el.getBoundingClientRect();
  const target = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  return r.width >= minWidth && r.height >= minHeight && el.contains(target);
}

function bounds(el) {
  const r = el.getBoundingClientRect();
  return [r.width, r.height, r.bottom];
}

function measureStrip(root, panel, refusal, nav = [], narration = null) {
  const strip = root.querySelector('[data-lora-send-permit]');
  const button = strip?.querySelector('[data-lora-send]');
  const readout = strip?.querySelector('.lora-send__readout');
  const outcome = strip?.querySelector('[data-lora-outcome]');
  const notice = strip?.querySelector('.safety-notice');
  const legal = strip?.querySelector('[data-lora-legal]');
  const lawLink = legal?.querySelector('a');
  const destination = strip?.querySelector('[data-lora-destination]');
  const back = document.querySelector('.btn-back');
  if (!button || !readout || !outcome || !notice || !legal || !destination ||
      !panel || !back || nav.includes(null)) {
    return {};
  }

  function lawLinkFits() {
    if (lawLink?.getAttribute('href') !== `/law?back=${location.pathname}#part15-ism` ||
        !visible(lawLink)) return false;
    const r = lawLink.getBoundingClientRect();
    const x = r.left + r.width / 2;
    const y = r.top + r.height / 2;
    return r.width >= 64 && [-31.5, 0, 31.5].every(offset =>
      lawLink.contains(document.elementFromPoint(x, y + offset)));
  }

  function stripFits() {
    const antenna = notice.getBoundingClientRect();
    const send = button.getBoundingClientRect();
    const readoutAboveLegal = readout.getBoundingClientRect().bottom <=
      legal.getBoundingClientRect().top;
    return [readout, notice, panel].every(visible) &&
      hit(back, 53, 64) && [button, destination, ...nav].every(el => hit(el)) &&
      (nav.length === 0 || readoutAboveLegal) &&
      (antenna.bottom <= send.top || antenna.left >= send.right) &&
      root.querySelectorAll('.safety-notice').length === 1;
  }
  const states = {idle: stripFits()};
  const parts = {panel: bounds(panel), notice: bounds(notice), legal: legal && bounds(legal),
                 input: destination && bounds(destination)};
  const settings = readout.querySelector('[data-lora-radio]');
  const noRepeat = strip.querySelector('[data-lora-no-repeat]');
  const repeat = strip.querySelector('[data-lora-repeat]');
  const notes = [noRepeat, repeat];
  const narrationSizes = [];
  const shapes = new Set();
  if (!noRepeat || !repeat) return {};
  outcome.hidden = false;
  settings.textContent = 'US · LONG_TURBO · frequency not reported · radio default';
  for (const [state, text] of [
    ['pending', 'Sending…'],
    ['handed', 'handed to the radio'],
    ['repeated', 'Previous send · a node repeated it'],
    ['no-repeat', 'Previous send · No node repeated it. A mesh of one hears nothing.'],
    ['relayed', 'Relayed. No destination acknowledgement yet.'],
    ['acknowledged', 'The destination acknowledged it.'],
    ['no-ack', 'No acknowledgement from the destination.'],
    ['error', 'The radio reports that transmit is disabled.'],
    ['lost', 'The radio connection wrote an incomplete frame.'],
    ['absent', refusal],
  ]) {
    if (state === 'absent') settings.textContent = 'Radio settings not reported';
    outcome.dataset.state = state;
    outcome.textContent = text;
    noRepeat.hidden = state !== 'no-repeat';
    repeat.hidden = state !== 'repeated';
    if (['handed', 'repeated', 'no-repeat'].includes(state)) {
      shapes.add(getComputedStyle(outcome).borderLeftStyle);
    }
    states[state] = stripFits() && visible(outcome) &&
      notes.every(note => note.hidden ? note.getClientRects().length === 0 : visible(note));
    if (!states[state]) parts[state] = {
      panel: visible(panel), notice: visible(notice),
      readout: [visible(readout), ...bounds(readout)],
      input: hit(destination), nav: [hit(back, 53, 64), ...[button, ...nav].map(el => hit(el))],
      antennaBeside: notice.getBoundingClientRect().left >= button.getBoundingClientRect().right,
    };
    if (narration) narrationSizes.push([narration.clientHeight, narration.scrollHeight]);
  }
  return {
    ...viewport(),
    send: bounds(button).slice(0, 2),
    controls: [back, button, ...nav].map(bounds),
    parts,
    states,
    visible: Object.values(states).every(Boolean),
    legalVisible: visible(legal) && !button.disabled &&
      legal.getBoundingClientRect().bottom <= button.getBoundingClientRect().top &&
      root.querySelectorAll('[data-lora-legal]').length === 1,
    legalLink: lawLinkFits(),
    refusalVisible: states.absent,
    shapes: shapes.size === 3,
    narration: narrationSizes,
    narrationFits: narrationSizes.every(([height, scroll]) => height >= 58 && scroll <= height + 1),
  };
}

function measureLoRa(expectedTheme, refusal) {
  const measures = measureStrip(document, document.querySelector('.rack__panel'), refusal);
  const destination = document.querySelector('[data-lora-destination]');
  const listed = document.querySelector('[data-lora-nodes] option')?.value;
  document.querySelector('[data-lora-send]')?.click();
  if (destination && listed) {
    destination.value = listed;
    document.querySelector('[data-lora-send]').click();
  }
  const destinationSend = JSON.stringify(window.loraRenderPosts) ===
    JSON.stringify(['^all', '!0000007c']);
  return {...measures, destinationSend};
}

function activeStage() {
  return document.querySelector('.stage-panel:not([hidden])');
}

function measurePredict(expectedTheme) {
  for (let step = 0; step < 3 && activeStage()?.dataset.stage !== 'predict'; step++) {
    activeStage()?.querySelector('[data-nav="next"]')?.click();
  }
  const predict = activeStage();
  if (predict?.dataset.stage !== 'predict') return {};
  const form = predict.querySelector('form[data-choice-commit]');
  const commit = form?.querySelector('.btn-commit');
  const next = predict.querySelector('[data-nav="next"]');
  const choices = [...predict.querySelectorAll('.predict-chip')];
  if (!commit || !next || !choices.length) return {};
  const hiddenAfter = ['observe', 'explain'].every(st => {
    const panel = document.querySelector(`.stage-panel[data-stage="${st}"]`);
    return panel && panel.hidden;
  });
  const sealed = commit.disabled && form.getAttribute('action') === '/api/predict?lesson_id=28' &&
    hiddenAfter;
  choices[0].click();
  const back = document.querySelector('.btn-back');
  const controls = [predict.querySelector('[data-nav="prev"]'), next, commit];
  return {
    ...viewport(), sealed, commit: bounds(commit),
    fits: visible(predict.querySelector('.safety-notice')) &&
      hit(back, 53, 64) && controls.every(el => hit(el)) &&
      choices.every(el => hit(el, 60)) && !commit.disabled,
  };
}

function measureTry(expectedTheme, refusal) {
  const button = document.querySelector('[data-lora-send]');
  if (!button || activeStage()?.dataset.stage !== 'predict') return {};
  button.click();
  const hiddenBefore = button.getClientRects().length === 0 && window.loraRenderPosts.length === 0;
  activeStage().querySelector('[data-nav="prev"]').click();
  const stage = activeStage();
  if (stage?.dataset.stage !== 'try') return {};
  const prev = stage.querySelector('[data-nav="prev"]');
  const next = stage.querySelector('[data-nav="next"]');
  const narration = stage.querySelector('.instrument .stage-panel__body');
  if (!narration) return {};
  const measures = measureStrip(stage, stage.querySelector('[data-lora-panel]'), refusal,
                                [prev, next], narration);
  const noNavigationSend = window.loraRenderPosts.length === 0;
  const destination = stage.querySelector('[data-lora-destination]');
  if (destination) destination.value = '!0000007d';
  button.click();
  const pending = stage.querySelector('[data-lora-outcome]').dataset.state === 'pending';
  next?.click();
  button.click();
  const explicitSendOnly = hiddenBefore && noNavigationSend && pending &&
    activeStage()?.dataset.stage === 'predict' && window.loraRenderPosts.length === 1;
  const destinationSend = window.loraRenderPosts[0] === '!0000007d';
  return {...measures, explicitSendOnly, destinationSend};
}
"""


def fixture():
    return f"""
window.loraRenderPosts = [];
const originalFetch = window.fetch.bind(window);
window.fetch = (input, init) => {{
  const path = new URL(typeof input === 'string' ? input : input.url, location.href).pathname;
  if (path === '/api/lora/send') {{
    window.loraRenderPosts.push(init.body ? JSON.parse(init.body).destination : null);
    return new Promise(() => {{}});
  }}
  if (path === '/api/lora') {{
    return Promise.resolve(new Response(JSON.stringify({{
      available: false, reason: {json.dumps(REFUSAL)}, packets: [], sends: [], radio: {{}},
      nodes: ['!0000007c'],
    }}), {{status: 503}}));
  }}
  return originalFetch(input, init);
}};
"""


def send_fits(measures):
    size = measures.get("send", [])
    return (measures.get("visible") and measures.get("refusalVisible") and measures.get("shapes")
            and measures.get("legalVisible") and measures.get("legalLink")
            and measures.get("destinationSend")
            and len(size) == 2 and all(64 <= dimension <= 80 for dimension in size))


def main(console):
    browser = connect()
    try:
        browser.call("Page.enable")
        browser.call("Emulation.setDeviceMetricsOverride",
                     {"width": 800, "height": 480, "deviceScaleFactor": 1, "mobile": False})
        browser.call("Page.addScriptToEvaluateOnNewDocument", {"source": fixture()})
        rack, lesson = (f"{console}{page}" for page in RENDER_CHECK["pages"])
        load_page(browser, rack)
        failed = False
        for theme in THEMES:
            theme_js = json.dumps(theme)
            refusal_js = json.dumps(REFUSAL)
            browser.ev(f"localStorage.setItem('sigint101.theme', {theme_js})")
            load_page(browser, rack)
            rack_measures = browser.ev(f"{MEASURE}\nmeasureLoRa({theme_js}, {refusal_js})") or {}
            load_page(browser, lesson)
            predict = browser.ev(f"{MEASURE}\nmeasurePredict({theme_js})") or {}
            trial = browser.ev(f"{MEASURE}\nmeasureTry({theme_js}, {refusal_js})") or {}
            for label, measures, fits in (
                ("LoRa rack", rack_measures, send_fits(rack_measures)),
                ("M28 Predict", predict, predict.get("fits") and predict.get("sealed")),
                ("M28 Try", trial, send_fits(trial) and trial.get("narrationFits")
                 and trial.get("explicitSendOnly")),
            ):
                ok = fits and measures.get("theme") == theme and measures.get("doc") == [800, 480]
                failed |= verdict(ok, f"{label} {theme}", measures)
        return int(failed)
    finally:
        leave_page(browser)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
