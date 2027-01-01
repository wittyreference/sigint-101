# ABOUTME: Measure the independent update server in the kiosk viewport through the render proxy.
# ABOUTME: Exercise long release text, both progress choices, and all switch results.
import sys
import tempfile
import threading
import time
from pathlib import Path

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
    url = fence(server.url)
    for screen in screens(server.session.store):
        server.session.screen = screen
        client.call("Page.navigate", {"url": "about:blank"})
        client.call("Page.navigate", {"url": url})
        for _ in range(200):
            if client.ev("document.readyState === 'complete' && !!document.querySelector('main')"):
                break
            time.sleep(0.02)
        else:
            raise RuntimeError("Update page did not load")
        result = client.call(
            "Runtime.evaluate", {"expression": MEASURE, "awaitPromise": True, "returnByValue": True}
        )["result"]["value"]
        if result != dict(size=[800, 480], bad=[], fonts=True):
            raise RuntimeError(f"{screen.title} {screen.notes[:1]} {result}")
    print("VERDICT: PASS - updates at 800x480")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        s = Store(Path(tmp))
        s.config = lambda: {"first_folder": str(ROOT)}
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
