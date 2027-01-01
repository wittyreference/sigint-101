# ABOUTME: Measure the independent update server in the kiosk viewport through the render proxy.
# ABOUTME: Exercise long release text, both progress choices, and all switch results.
import json
import re
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from render_proxy import make_handler
from render_scroll import connect, fence, leave_page

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from device_updates import page  # noqa: E402
from device_updates.store import Store  # noqa: E402

RENDER_CHECK = {"name": "updates", "pages": ("/",), "scratch": True}

MEASURE = """
(async () => {
  await document.fonts.ready;
  const root = document.documentElement;
  const buttons = [...document.querySelectorAll("button")];
  const elements = [...document.querySelectorAll("button,header,footer,main,article,p,h1")];
  return {
    size: [root.scrollWidth, root.scrollHeight],
    bad: elements.filter(el => {
      const r = el.getBoundingClientRect();
      return r.top < 0 || r.left < 0 || r.right > 800 || r.bottom > 480 ||
        el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1 ||
        parseFloat(getComputedStyle(el).fontSize) < 20 ||
        (buttons.includes(el) && (r.height < 72 || r.width < 72));
    }).map(el => el.tagName),
    fonts: [...document.fonts].every(f => f.status === "loaded")
  };
})()
"""


def check_labels(client):
    year = datetime.now().year
    labels = []
    for start in (datetime(year, 1, 1), datetime(2000, 1, 1)):
        day = start
        while day.year == start.year:
            labels.append(page.progress_label(day.timestamp()))
            day += timedelta(days=1)
    wrapped = client.ev("""
        (() => {
          const today = document.querySelector('[value=today]');
          const older = document.querySelector('[value=older]');
          const range = document.createRange();
          for (const label of [older.textContent, ...LABELS]) {
            older.textContent = label;
            for (const button of [today, older]) {
              range.selectNodeContents(button);
              if (range.getClientRects().length !== 1 || button.scrollWidth > button.clientWidth)
                return button.textContent;
            }
          }
          return "";
        })()
    """.replace("LABELS", json.dumps(labels)))
    if wrapped != "":
        raise RuntimeError(f"Progress choice does not fit on one line: {wrapped}")


def screens(s):
    (s.copies / "before-1-1").mkdir()
    for line in (
        "W" * 160,
        "界" * 160,
        ("A clearer first lesson. " * 7)[:160],
        ("a" * 32 + " ") * 4 + "a" * 28,
    ):
        notes = [line] * 4
        yield page.offer(dict(number=999999999, says=notes))
        yield page.choices(s, dict(before="before-1-1", missing=notes), True)
    yield page.menu_screen(s, {"looked": 1}, {"number": 999999999})
    for step in range(1, 5):
        yield page.working(step)
    for title in page.RESULTS:
        yield page.result_screen(s, title)


def check(client, server):
    client.call(
        "Emulation.setDeviceMetricsOverride",
        dict(width=800, height=480, deviceScaleFactor=1, mobile=False),
    )
    # Only this disposable update server receives taps. The course stays read-only.
    class UpdatesProxy(make_handler(server.url)):
        def do_POST(self):
            if re.fullmatch(re.escape(server.prefix) + r"(review|drawn/[0-9]+)", self.path):
                self._forward()
            else:
                self._refuse_method()

    url = fence(server.url, handler=UpdatesProxy)
    session = server.session
    session.info = dict(number=1, says=["Read"])

    def wait_drawn(sequence):
        for _ in range(200):
            with session.lock:
                if session.sequence == sequence and session.drawn:
                    return
            time.sleep(0.02)
        raise RuntimeError(f"Screen {sequence} did not report being drawn")

    for screen in screens(session.store):
        session.screen = screen
        client.call("Page.navigate", {"url": "about:blank"})
        client.call("Page.navigate", {"url": url})
        for _ in range(200):
            if client.ev("document.readyState === 'complete' && !!document.querySelector('main')"):
                break
            time.sleep(0.02)
        else:
            raise RuntimeError("Update page did not load")
        if not screen.working:
            wait_drawn(session.sequence)
        result = client.call(
            "Runtime.evaluate", {"expression": MEASURE, "awaitPromise": True, "returnByValue": True}
        )["result"]["value"]
        if result != dict(size=[800, 480], bad=[], fonts=True):
            raise RuntimeError(f"{screen.title} {screen.notes[:1]} {result}")
        if "today" in page.actions(screen):
            check_labels(client)
        if screen.title == "Updates":
            expected = session.sequence + 1
            client.ev("document.querySelector('[value=review]').click()")
            wait_drawn(expected)
    print("VERDICT: PASS - updates at 800x480")


def main():
    # The dated button needs progress and copies on the same filesystem.
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        s = Store(Path(tmp))
        s.config = lambda: {"first_folder": str(ROOT), "answer_seconds": 60}
        session = page.Session(s, True, dict(status="menu", note={}))
        with page.Server(session) as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                client = connect()
                try:
                    check(client, server)
                finally:
                    leave_page(client)
            finally:
                server.shutdown()
                thread.join()


if __name__ == "__main__":
    main()
