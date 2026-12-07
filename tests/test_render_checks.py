# ABOUTME: Tests render tools' verdicts and behavior when Chrome disconnects.
# ABOUTME: A fake DevTools endpoint stands in for Chrome; the scripts run as real processes.

import base64
import errno
import json
import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from tests.render_routes import CHECKS, RENDER_CHECK_PAGES, RENDER_DIR
from tools.render.check_specs import Check, discover_checks

pytestmark = pytest.mark.slow

REPO = Path(__file__).resolve().parent.parent
CHECK = RENDER_DIR / "render_check.py"
LIVE_CONSOLE_PORT = 8008   # the kiosk's own console (make run), which a check must never default to
# Upper bound (never a sleep) for make render-check runs that execute every check under load.
RENDER_MAKE_TIMEOUT_S = 60

def render_tool(stem):
    return RENDER_DIR / f"render_{stem}.py"


# Runs a script as __main__ with time.sleep made instant: the checks wait seconds for a real page
# to settle, and the fake answers at once. Nothing else changes, so the process's exit status is
# the script's own. Two tests below run the scripts plainly, sleeps and all.
FAST = (
    "import pathlib, runpy, sys, time\n"
    "time.sleep = lambda seconds: None\n"
    "script = sys.argv.pop(1)\n"
    "sys.path.insert(0, str(pathlib.Path(script).parent))\n"
    "runpy.run_path(script, run_name='__main__')\n"
)

# An expression that throws in the page: Chrome answers with exceptionDetails and no value.
THROWS = object()

# A piece of each measuring expression, to tell them apart.
EXPLAIN = 'data-stage="explain"'
HOME = "querySelector('.tiles')"
CARD = "exam-figure__open"
OVERLAY = "exam-figure:target"
FIGURE_ESCAPE = "openerFocused"
DEMO_FIT = "})('demo')"
PREDICT_FIT = "})('predict')"

EXPLAIN_OK = {"hasBody": True, "overflowY": "auto", "scrollH": 900, "clientH": 400,
              "scrollable": True, "hasCompleteBtn": True, "btnBottom": 470, "viewportH": 480}
HOME_OK = {"overflowY": "auto", "gridAutoRows": "auto", "tiles": 12, "tilesWithClippedMeta": 0,
           "clipped": [], "scrollH": 900, "clientH": 400, "viewportH": 480}
CARD_OK = {"theme": "dark", "commitBottom": 470, "openW": 200, "openH": 80, "docScroll": 480,
           "vh": 480}
OVERLAY_OK = {"imgW": 700, "imgH": 400, "barBottom": 470, "barH": 40,
              "closeBottom": 476, "closeH": 72, "closeFocused": True, "loaded": 1200}
FIGURE_ESCAPE_OK = {"closed": True, "openerFocused": True}
NEXT_FITS = {"name": "Next step", "left": 520, "top": 404, "right": 800, "bottom": 480,
             "clipped": False}
CHOICE_FITS = {"name": "A Screen + storage", "left": 0, "top": 320, "right": 250,
               "bottom": 396, "clipped": False}
COMMIT_FITS = {**NEXT_FITS, "name": "Commit prediction"}
DEMO_FITS = {"primaryBottom": 480, "controls": [NEXT_FITS]}
PREDICT_FITS = {"primaryBottom": 480, "controls": [CHOICE_FITS, COMMIT_FITS]}
PREDICT_KEY_BELOW = {**PREDICT_FITS,
                     "controls": [{**CHOICE_FITS, "bottom": 480.25}, COMMIT_FITS]}


def _ws_frame(payload):
    """A server's websocket text frame: unmasked, as Chrome sends them."""
    head = bytearray([0x81])
    n = len(payload)
    if n < 126:
        head.append(n)
    elif n < 65536:
        head.append(126)
        head += struct.pack(">H", n)
    else:
        head.append(127)
        head += struct.pack(">Q", n)
    return bytes(head) + payload


class FakeDevTools:
    """Chrome's DevTools endpoint on 127.0.0.1, as far as the render checks use it.

    `answers` maps a piece of an evaluated expression to the value the page gives back, or to
    THROWS, or to a function of the loaded page's URL that gives one. document.readyState is
    always "complete"; any other expression gives no value.
    `disconnect_at` can end the connection during the handshake or the first reply frame.
    """

    def __init__(self, answers, *, disconnect_at=None, blank_fails=False, errors=(),
                 polls=False, drop_on_blank=False):
        self.answers = answers
        self.disconnect_at = disconnect_at
        # A navigation to about:blank that Chrome refuses: the page stays where it was.
        self.blank_fails = blank_fails
        # Methods Chrome answers with a protocol error instead of a result.
        self.errors = set(errors)
        # DevTools going away mid-teardown: the connection drops when about:blank is asked for,
        # and the page stays where it was.
        self.drop_on_blank = drop_on_blank
        # Every DevTools command a check sent, in order, as (method, params). A websocket that
        # closes adds ("<closed>", {}); a GET of /mark/<name> adds ("<mark>", {"name": name}).
        self.calls = []
        self.url = "about:blank"
        self.page_closed = False
        self.browser_gone = False
        self.sessions = 0
        # Signalled each time a session ends, after its close is recorded (settled).
        self.idle = threading.Condition()
        self.server = socket.create_server(("127.0.0.1", 0))
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()
        if polls:
            threading.Thread(target=self._poll, daemon=True).start()

    def settled(self, timeout=5):
        """The calls, once every session has ended and its close is recorded (or at timeout)."""
        with self.idle:
            self.idle.wait_for(lambda: self.sessions == 0, timeout)
        return self.calls

    def close(self):
        self.browser_gone = True
        try:
            self.server.shutdown(socket.SHUT_RDWR)
        finally:
            self.server.close()

    def _poll(self):
        """The page's own polls, as a real page makes them once no DevTools session blocks them.

        Only a loaded console page polls: not about:blank, not a closed page, not a page whose
        browser has gone.
        """
        from urllib.request import ProxyHandler, Request, build_opener
        opener = build_opener(ProxyHandler({}))
        while not self.browser_gone:
            url = self.url or ""
            if self.sessions == 0 and not self.page_closed and url.startswith("http"):
                origin = "/".join(url.split("/")[:3])
                # The lesson page's open post, and a panel's poll.
                for request in (Request(f"{origin}/api/opened?lesson_id=1", data=b"",
                                        method="POST"),
                                Request(f"{origin}/api/decode")):
                    try:
                        opener.open(request, timeout=2).close()
                    except OSError:
                        pass
            threading.Event().wait(0.02)

    def _serve(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn):
        with conn:
            head = b""
            while b"\r\n\r\n" not in head:
                chunk = conn.recv(4096)
                if not chunk:
                    return
                head += chunk
            head, rest = head.split(b"\r\n\r\n", 1)
            path = head.split(b" ", 2)[1].decode()
            if b"upgrade: websocket" in head.lower():
                if self.disconnect_at == "handshake":
                    return
                conn.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                             b"Connection: Upgrade\r\n\r\n")
                with self.idle:
                    self.sessions += 1
                    self.calls.append(("<open>", {}))
                try:
                    self._websocket(conn, rest)
                finally:
                    with self.idle:
                        self.sessions -= 1
                        self.idle.notify_all()
                return
            if path.startswith("/mark/"):
                self.calls.append(("<mark>", {"name": path[len("/mark/"):]}))
                body, status = b"{}", b"200 OK"
            elif path == "/json/version":
                url = f"ws://127.0.0.1:{self.port}/devtools/browser/fake"
                body = json.dumps({"webSocketDebuggerUrl": url}).encode()
                status = b"200 OK"
            elif path in ("/json", "/json/list"):
                url = f"ws://127.0.0.1:{self.port}/devtools/page/fake"
                pages = [] if self.page_closed else [
                    {"type": "page", "id": "page-1", "webSocketDebuggerUrl": url}]
                body = json.dumps(pages).encode()
                status = b"200 OK"
            else:
                body, status = b"{}", b"404 Not Found"
            conn.sendall(b"HTTP/1.1 " + status + b"\r\nContent-Type: application/json\r\n"
                         b"Content-Length: %d\r\nConnection: close\r\n\r\n" % len(body) + body)

    def _websocket(self, conn, buf):
        def need(n):
            nonlocal buf
            while len(buf) < n:
                chunk = conn.recv(65536)
                if not chunk:
                    raise EOFError
                buf += chunk

        try:
            while True:
                need(2)
                n, off = buf[1] & 0x7F, 2
                if n == 126:
                    need(4)
                    n, off = struct.unpack(">H", buf[2:4])[0], 4
                elif n == 127:
                    need(10)
                    n, off = struct.unpack(">Q", buf[2:10])[0], 10
                need(off + 4 + n)
                mask = buf[off:off + 4]
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(buf[off + 4:off + 4 + n]))
                buf = buf[off + 4 + n:]
                msg = json.loads(data)
                if (self.drop_on_blank and msg["method"] == "Page.navigate"
                        and msg.get("params", {}).get("url") == "about:blank"):
                    self.calls.append((msg["method"], msg.get("params", {})))
                    self.calls.append(("<closed>", {}))
                    conn.shutdown(socket.SHUT_RDWR)
                    return
                result = self._result(msg)
                if msg["method"] in self.errors:
                    reply = {"id": msg["id"],
                             "error": {"code": -32000, "message": f"{msg['method']} refused"}}
                else:
                    reply = {"id": msg["id"], "result": result}
                frame = _ws_frame(json.dumps(reply).encode())
                if self.disconnect_at == "frame":
                    conn.sendall(frame[:-1])
                    return
                conn.sendall(frame)
        except (EOFError, OSError):
            self.calls.append(("<closed>", {}))
            return

    def _result(self, msg):
        method, params = msg["method"], msg.get("params", {})
        self.calls.append((method, params))
        if method in self.errors:
            return {}
        if method == "Target.getTargets":
            pages = [] if self.page_closed else [{"type": "page", "targetId": "page-1"}]
            return {"targetInfos": pages}
        if method == "Target.closeTarget":
            self.page_closed = True
            return {"success": True}
        if method == "Target.createTarget":
            self.page_closed, self.url = False, params.get("url", "about:blank")
            return {"targetId": "page-1"}
        if method == "Target.attachToTarget":
            return {"sessionId": "attached-1"}
        if method == "Page.captureScreenshot":
            return {"data": base64.b64encode(b"a png").decode()}
        if method == "Page.navigate":
            if self.blank_fails and params.get("url") == "about:blank":
                return {"frameId": "page-1", "errorText": "net::ERR_ABORTED"}
            self.url = params.get("url")
        if method != "Runtime.evaluate":
            return {}
        expression = params["expression"]
        if expression == "document.readyState":
            return {"result": {"type": "string", "value": "complete"}}
        if expression == "location.href":
            return {"result": {"type": "string", "value": self.url}}
        for piece, value in self.answers.items():
            if piece in expression:
                if callable(value):     # an answer that depends on the page loaded
                    value = value(self.url or "")
                if value is THROWS:
                    return {"result": {"type": "object", "subtype": "error"},
                            "exceptionDetails": {"text": "Uncaught"}}
                return {"result": {"type": "object", "value": value}}
        return {"result": {"type": "undefined"}}


@pytest.fixture
def devtools():
    made = []

    def make(answers, *, disconnect_at=None, blank_fails=False, errors=(), drop_on_blank=False):
        fake = FakeDevTools(answers, disconnect_at=disconnect_at, blank_fails=blank_fails,
                            errors=errors, drop_on_blank=drop_on_blank)
        made.append(fake)
        return fake.port

    make.made = made
    yield make
    for fake in made:
        fake.close()


@pytest.fixture
def closed_port():
    """Hold a loopback port without listening so connects fail even during parallel tests."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        yield sock.getsockname()[1]


def test_unreachable_render_port_stays_reserved(closed_port):
    with socket.socket() as contender:
        with pytest.raises(OSError) as unavailable:
            contender.bind(("127.0.0.1", closed_port))
        assert unavailable.value.errno == errno.EADDRINUSE


def run(script, *args, port, fast=True, timeout=60):
    env = dict(os.environ, CDP_PORT=str(port), no_proxy="127.0.0.1", NO_PROXY="127.0.0.1")
    if fast:
        cmd = [sys.executable, "-c", FAST, str(script), *args]
    else:
        cmd = [sys.executable, str(script), *args]
    return subprocess.run(cmd, cwd=REPO, env=env, capture_output=True, text=True, timeout=timeout)


def _verdicts(proc):
    return [line for line in proc.stdout.splitlines() if line.startswith("VERDICT")]


def assert_ends(proc, status, verdict):
    """The check printed one verdict, as its last line, then exited with `status`, no traceback."""
    lines = proc.stdout.strip().splitlines()
    assert _verdicts(proc) == [verdict], proc.stdout
    assert lines[-1] == verdict, proc.stdout
    assert proc.stderr == ""
    assert proc.returncode == status, (proc.returncode, proc.stdout)


def assert_no_pass(proc):
    """An error ends the check non-zero, and it never claims a PASS."""
    assert proc.returncode != 0, proc.stdout
    assert "VERDICT: PASS" not in proc.stdout


FIT_CASES = {
    "pass": (DEMO_FITS, PREDICT_FITS, 0, "VERDICT: PASS"),
    "choice-below-screen": (
        DEMO_FITS, PREDICT_KEY_BELOW, 1,
        "VERDICT: FAIL - predict: A Screen + storage is outside 800x480 (0, 320, 250, 480.25)",
    ),
    "button-right-of-screen": (
        {**DEMO_FITS, "controls": [{**NEXT_FITS, "right": 800.25}]}, PREDICT_FITS, 1,
        "VERDICT: FAIL - demo: Next step is outside 800x480 (520, 404, 800.25, 480)",
    ),
    "clipped-choice": (
        DEMO_FITS, {**PREDICT_FITS, "controls": [{**CHOICE_FITS, "clipped": True}, COMMIT_FITS]}, 1,
        "VERDICT: FAIL - predict: A Screen + storage is clipped",
    ),
}


@pytest.mark.parametrize("case", FIT_CASES.values(), ids=FIT_CASES.keys())
def test_render_fit_exits_0_only_when_all_controls_fit(devtools, tmp_path, case):
    demo, predict, status, verdict = case
    shot = tmp_path / "predict.png"
    port = devtools({DEMO_FIT: demo, PREDICT_FIT: predict})
    proc = run(render_tool("fit"), "http://127.0.0.1:1/lesson/29", str(shot), port=port)
    assert_ends(proc, status, verdict)
    assert "800x480  demo Next bottom = 480px  predict Commit bottom = 480px" in proc.stdout
    assert shot.is_file()


@pytest.mark.parametrize("predict", [THROWS, {"err": "missing stage panel"}],
                         ids=["no-result", "no-stage"])
def test_render_fit_cannot_pass_without_a_measurement(devtools, tmp_path, predict):
    port = devtools({DEMO_FIT: DEMO_FITS, PREDICT_FIT: predict})
    proc = run(render_tool("fit"), "http://127.0.0.1:1/lesson/29", str(tmp_path / "predict.png"),
               port=port)
    assert_no_pass(proc)
    assert proc.returncode == 1
    assert _verdicts(proc)[0].startswith("VERDICT: FAIL - predict:")


def test_render_fit_cannot_pass_without_devtools(tmp_path, closed_port):
    proc = run(render_tool("fit"), "http://127.0.0.1:1/lesson/29", str(tmp_path / "predict.png"),
               port=closed_port, timeout=3)
    assert_no_pass(proc)


SCROLL_CASES = {
    "explain-pass": ("explain", {EXPLAIN: EXPLAIN_OK}, 0, "VERDICT: PASS"),
    "explain-not-scrollable": ("explain", {EXPLAIN: {**EXPLAIN_OK, "scrollable": False}}, 1,
                               "VERDICT: FAIL"),
    "explain-button-below-screen": ("explain", {EXPLAIN: {**EXPLAIN_OK, "btnBottom": 520}}, 1,
                                    "VERDICT: FAIL"),
    # The early return: the page has no explain stage (a missing or unloaded page, or the
    # prediction not committed).
    "explain-no-panel": ("explain", {EXPLAIN: {"err": "no explain panel (prediction committed?)"}},
                         1, "VERDICT: FAIL - no explain panel (prediction committed?)"),
    # The early return: the measuring expression threw in the page, so there is no result.
    "explain-no-result": ("explain", {EXPLAIN: THROWS}, 1, "VERDICT: FAIL - no result"),
    "home-pass": ("home", {HOME: HOME_OK}, 0, "VERDICT: PASS"),
    "home-clipped-tiles": ("home", {HOME: {**HOME_OK, "tilesWithClippedMeta": 2,
                                           "clipped": ["T1", "T2"]}}, 1, "VERDICT: FAIL"),
    "home-no-grid": ("home", {HOME: {"err": "no .tiles grid"}}, 1,
                     "VERDICT: FAIL - no .tiles grid"),
}


@pytest.mark.parametrize("case", SCROLL_CASES.values(), ids=SCROLL_CASES.keys())
def test_render_scroll_exits_0_only_on_pass(devtools, case):
    mode, answers, status, verdict = case
    proc = run(render_tool("scroll"), "http://127.0.0.1:1/lesson/2", mode, port=devtools(answers))
    assert_ends(proc, status, verdict)


def test_render_scroll_run_plainly_exits_1_on_fail(devtools):
    port = devtools({EXPLAIN: {**EXPLAIN_OK, "scrollable": False}})
    proc = run(render_tool("scroll"), "http://127.0.0.1:1/lesson/2", "explain",
               port=port, fast=False)
    assert_ends(proc, 1, "VERDICT: FAIL")


def test_render_scroll_with_no_browser_exits_non_zero(closed_port):
    proc = run(render_tool("scroll"), "http://127.0.0.1:1/lesson/2", "explain", port=closed_port)
    assert_no_pass(proc)


@pytest.mark.parametrize("script", [render_tool("scroll"), render_tool("fit")],
                         ids=["scroll", "fit"])
@pytest.mark.parametrize("disconnect_at", ["handshake", "frame"])
def test_render_exits_when_devtools_disconnects(devtools, script, disconnect_at):
    port = devtools({}, disconnect_at=disconnect_at)
    proc = run(script, "http://127.0.0.1:1/lesson/2", port=port, timeout=3)
    assert proc.returncode == 1
    assert proc.stderr.strip() == "Chrome DevTools connection closed"
    assert _verdicts(proc) == []


FIGURE_CASES = {
    "pass": ({FIGURE_ESCAPE: FIGURE_ESCAPE_OK, CARD: CARD_OK, OVERLAY: OVERLAY_OK},
             0, "VERDICT: PASS"),
    "commit-below-screen": ({FIGURE_ESCAPE: FIGURE_ESCAPE_OK,
                             CARD: {**CARD_OK, "commitBottom": 520}, OVERLAY: OVERLAY_OK},
                            1, "VERDICT: FAIL"),
    "card-scrolls": ({FIGURE_ESCAPE: FIGURE_ESCAPE_OK,
                      CARD: {**CARD_OK, "docScroll": 600}, OVERLAY: OVERLAY_OK},
                     1, "VERDICT: FAIL"),
    "image-not-loaded": ({FIGURE_ESCAPE: FIGURE_ESCAPE_OK, CARD: CARD_OK,
                          OVERLAY: {**OVERLAY_OK, "loaded": 0}},
                         1, "VERDICT: FAIL"),
    "overlay-not-open": ({FIGURE_ESCAPE: FIGURE_ESCAPE_OK, CARD: CARD_OK,
                          OVERLAY: {"err": "overlay not open"}},
                         1, "VERDICT: FAIL"),
    "overlay-threw": ({FIGURE_ESCAPE: FIGURE_ESCAPE_OK, CARD: CARD_OK, OVERLAY: THROWS},
                      1, "VERDICT: FAIL"),
    "close-too-short": ({FIGURE_ESCAPE: FIGURE_ESCAPE_OK, CARD: CARD_OK,
                         OVERLAY: {**OVERLAY_OK, "closeH": 63}},
                        1, "VERDICT: FAIL"),
    "close-too-tall": ({FIGURE_ESCAPE: FIGURE_ESCAPE_OK, CARD: CARD_OK,
                        OVERLAY: {**OVERLAY_OK, "closeH": 85}},
                       1, "VERDICT: FAIL"),
    "close-below-screen": ({FIGURE_ESCAPE: FIGURE_ESCAPE_OK, CARD: CARD_OK,
                            OVERLAY: {**OVERLAY_OK, "closeBottom": 484}},
                           1, "VERDICT: FAIL"),
    "close-not-focused": ({FIGURE_ESCAPE: FIGURE_ESCAPE_OK, CARD: CARD_OK,
                           OVERLAY: {**OVERLAY_OK, "closeFocused": False}},
                          1, "VERDICT: FAIL"),
    "escape-stays-open": ({FIGURE_ESCAPE: {**FIGURE_ESCAPE_OK, "closed": False},
                           CARD: CARD_OK, OVERLAY: OVERLAY_OK},
                          1, "VERDICT: FAIL"),
    "escape-no-focus-return": ({FIGURE_ESCAPE: {**FIGURE_ESCAPE_OK, "openerFocused": False},
                                CARD: CARD_OK, OVERLAY: OVERLAY_OK},
                               1, "VERDICT: FAIL"),
}


@pytest.mark.parametrize("case", FIGURE_CASES.values(), ids=FIGURE_CASES.keys())
def test_render_figure_exits_0_only_on_pass(devtools, tmp_path, case):
    answers, status, verdict = case
    proc = run(render_tool("figure"), "http://127.0.0.1:1/exam", "dark", str(tmp_path / "fig"),
               port=devtools(answers))
    assert_ends(proc, status, verdict)


def test_render_figure_run_plainly_exits_1_on_fail(devtools, tmp_path):
    port = devtools({FIGURE_ESCAPE: FIGURE_ESCAPE_OK, CARD: CARD_OK,
                     OVERLAY: {"err": "overlay not open"}})
    proc = run(render_tool("figure"), "http://127.0.0.1:1/exam", "dark", str(tmp_path / "fig"),
               port=port, fast=False)
    assert_ends(proc, 1, "VERDICT: FAIL")


def test_render_figure_errors_exit_non_zero(devtools, tmp_path, closed_port):
    out = str(tmp_path / "fig")
    # The card's expression threw: a page with no app on it (an error page, a wrong address).
    assert_no_pass(run(render_tool("figure"), "http://127.0.0.1:1/exam", "dark", out,
                       port=devtools({FIGURE_ESCAPE: FIGURE_ESCAPE_OK, CARD: THROWS,
                                      OVERLAY: OVERLAY_OK})))
    # No browser listening.
    assert_no_pass(run(render_tool("figure"), "http://127.0.0.1:1/exam", "dark", out,
                       port=closed_port))
    # The screenshots cannot be saved: their folder does not exist.
    assert_no_pass(run(render_tool("figure"), "http://127.0.0.1:1/exam", "dark",
                       str(tmp_path / "missing" / "fig"),
                       port=devtools({FIGURE_ESCAPE: FIGURE_ESCAPE_OK, CARD: CARD_OK,
                                      OVERLAY: OVERLAY_OK})))
    # No page address given.
    assert_no_pass(run(render_tool("figure"), port=closed_port))


@pytest.fixture
def console_url():
    class Console(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200 if self.path == "/" else 404)
            self.end_headers()

        def log_message(self, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), Console) as server:
        worker = threading.Thread(target=server.serve_forever)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            worker.join()


@pytest.fixture
def render_make(tmp_path, console_url, devtools, strays, request):
    """Exercise the repo's Makefile and runner with stand-ins for the browser and checks."""
    screen = tmp_path / "tools" / "render"
    screen.mkdir(parents=True)
    (screen / "render_check.py").symlink_to(REPO / "tools" / "render" / "render_check.py")
    # The environment running this suite stands in for the checkout's .venv, whole: the scratch
    # console needs its packages, which a lone link to the interpreter would not find.
    (tmp_path / ".venv").symlink_to(sys.prefix, target_is_directory=True)
    assert (tmp_path / ".venv" / "bin" / "python").exists()
    path = tmp_path / "bin"
    path.mkdir()
    # The browser a chromium wrapper launches: it keeps writing into the profile until signalled,
    # the way the real one does after its wrapper has gone.
    browser = tmp_path / "browser_child.py"
    browser.write_text(
        "import os, sys, time\n"
        "from pathlib import Path\n"
        "default = Path(sys.argv[1]) / 'Default'\n"
        "Path(sys.argv[2]).write_text(str(os.getpid()))\n"
        "end, n = time.monotonic() + 20, 0\n"
        "while time.monotonic() < end:\n"
        "    try:\n"
        "        default.mkdir(parents=True, exist_ok=True)\n"
        "        (default / f'cache{n % 50}').write_text('x')\n"
        "    except OSError:\n"
        "        pass\n"
        "    n += 1\n"
        "    time.sleep(0.005)\n",
        encoding="utf-8",
    )
    chromium = path / "chromium"
    chromium.write_text(
        f"#!{sys.executable}\n"
        "import os, sys, time\n"
        "profile = next(arg.split('=', 1)[1] for arg in sys.argv[1:]\n"
        "               if arg.startswith('--user-data-dir='))\n"
        "if os.environ.get('CHROMIUM_EXITS'):\n"
        "    sys.exit(3)\n"
        "os.mkdir(profile)\n"
        "if os.environ.get('CHROMIUM_FORKS'):\n"
        "    import subprocess\n"
        "    with open(os.environ['CHROMIUM_FORKS'] + '.wrapper', 'w', encoding='utf-8') as f:\n"
        "        f.write(str(os.getpid()))\n"
        f"    subprocess.Popen([sys.executable, {str(browser)!r}, profile,\n"
        "                      os.environ['CHROMIUM_FORKS']],\n"
        "                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
        "if os.environ.get('MARK_STOP'):\n"
        "    import signal, socket\n"
        "    def stopped(*_):\n"
        "        with socket.create_connection(\n"
        "                ('127.0.0.1', int(os.environ['FAKE_CDP_PORT'])), 5) as sock:\n"
        "            sock.sendall(b'GET /mark/chromium-stopped HTTP/1.0\\r\\n\\r\\n')\n"
        "            sock.recv(64)\n"
        "        os._exit(0)\n"
        "    signal.signal(signal.SIGTERM, stopped)\n"
        "with open(os.path.join(profile, 'DevToolsActivePort'), 'w', encoding='utf-8') as f:\n"
        "    f.write(os.environ['FAKE_CDP_PORT'] + '\\n')\n"
        "time.sleep(30)\n",
        encoding="utf-8",
    )
    chromium.chmod(0o755)
    for check in CHECKS:
        _, *fields = check._fields
        declaration = {field: getattr(check, field) for field in fields}
        (screen / check.path.name).write_text(
            f"RENDER_CHECK = {declaration!r}\n"
            "import os, sys\n"
            "name = os.path.basename(__file__)\n"
            "assert os.environ['CDP_PORT'] == os.environ['FAKE_CDP_PORT']\n"
            "if name == 'render_scroll.py':\n"
            "    assert sys.argv[2] == 'home'\n"
            "assert 'RENDER_URL' not in os.environ\n"
            "assert ('RENDER_FENCE' not in os.environ) == RENDER_CHECK['scratch']\n"
            "print('ran', name, *sys.argv[1:2], flush=True)\n"
            "if os.environ.get('MARK_CHECKS'):\n"
            "    import socket\n"
            "    with socket.create_connection(\n"
            "            ('127.0.0.1', int(os.environ['FAKE_CDP_PORT'])), 10) as sock:\n"
            "        sock.sendall(f'GET /mark/{name} HTTP/1.0\\r\\n\\r\\n'.encode())\n"
            "        sock.recv(64)\n"
            "if name == 'render_scroll.py' and os.environ.get('PROBE_CONSOLE'):\n"
            "    from urllib.request import urlopen\n"
            "    with urlopen(sys.argv[1], timeout=10) as page:\n"
            "        print('console', page.status, b'SIGINT 101' in page.read(), flush=True)\n"
            "if name == os.environ.get('STALL_CHECK'):\n"
            "    import time\n"
            "    time.sleep(60)\n"
            "sys.exit(7 if name == os.environ.get('FAILING_CHECK') else 0)\n",
            encoding="utf-8",
        )
    make = shutil.which("make")
    assert make, "the render-check tests require make"

    def environment(fit_answers, overrides, blank_fails=False, errors=()):
        """The check's environment; an override of None removes that variable."""
        port = devtools(fit_answers or {}, blank_fails=blank_fails, errors=errors)
        env = dict(os.environ, PATH=str(path), RENDER_URL=console_url, TMPDIR=str(tmp_path),
                   FAKE_CDP_PORT=str(port),
                   no_proxy="127.0.0.1", NO_PROXY="127.0.0.1")
        for name, value in overrides.items():
            if value is None:
                env.pop(name, None)
            else:
                env[name] = value
        return env

    def run_make(*, has_chromium=True, fit_answers=None, timeout=RENDER_MAKE_TIMEOUT_S,
                 blank_fails=False, errors=(), real=(), **overrides):
        """Run make render-check with these stand-ins; the scripts in `real` run for real."""
        if not has_chromium:
            chromium.unlink()
        if fit_answers is not None:
            real = (*real, render_tool("fit"))
        for script in real:
            (screen / script.name).unlink()
            (screen / script.name).symlink_to(script)
        env = environment(fit_answers, overrides, blank_fails, errors)
        cmd = [make, "--no-print-directory", "-f", str(REPO / "Makefile"), "render-check"]
        started = time.monotonic()
        proc = subprocess.Popen(cmd, cwd=tmp_path, env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, start_new_session=True)
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            elapsed = time.monotonic() - started
            for sig, wait_s in ((signal.SIGTERM, 2.0), (signal.SIGKILL, 5.0)):
                try:
                    os.killpg(proc.pid, sig)
                except ProcessLookupError:
                    break
                try:
                    proc.wait(timeout=wait_s)
                    break
                except subprocess.TimeoutExpired:
                    pass
            raise AssertionError(
                f"render_make timed out in {request.node.name} after {elapsed:.2f}s "
                f"(limit {timeout}s)"
            ) from exc
        return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)

    def start(**overrides):
        """Start the runner itself, as make would, and hand back the process to signal."""
        return subprocess.Popen([str(tmp_path / ".venv" / "bin" / "python"),
                                 str(screen / "render_check.py")], cwd=tmp_path,
                                env=environment(None, overrides), stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)

    run_make.start = start
    run_make.calls = lambda: devtools.made[-1].settled()
    run_make.screen = screen
    return run_make


def test_make_render_check_fails_when_render_fit_detects_overflow(render_make):
    # Both fit runs measure a predict stage (/lesson/29, then /lesson/39), and both see it.
    proc = render_make(fit_answers={DEMO_FIT: DEMO_FITS, PREDICT_FIT: PREDICT_KEY_BELOW})
    assert proc.returncode != 0, proc.stdout
    assert "render_fit.py exited with status 1" in proc.stderr
    assert _verdicts(proc) == [FIT_CASES["choice-below-screen"][-1]] * 2


# --- C69: /lesson/39 (the Wi-Fi survey's predict) is one of the fit runs --------------------------


def _fails_on_lesson_39(fits, defect):
    """A page answer that measures `defect` on /lesson/39 and `fits` on every other page."""
    return lambda url: defect if urlsplit(url).path == "/lesson/39" else fits


def test_a_fit_failure_on_lesson_39_fails_the_run(render_make):
    # M39's predict fits 800x480 by 3 px. A chip or prompt that adds a line must fail the run,
    # while /lesson/29 still fits.
    proc = render_make(fit_answers={
        DEMO_FIT: DEMO_FITS, PREDICT_FIT: _fails_on_lesson_39(PREDICT_FITS, PREDICT_KEY_BELOW)})
    assert proc.returncode != 0, (proc.stdout, proc.stderr)
    assert "render_fit.py exited with status 1" in proc.stderr
    assert _verdicts(proc) == ["VERDICT: PASS", FIT_CASES["choice-below-screen"][-1]]
    proxy, _ = _proxy_url(proc)
    loaded = [params["url"] for method, params in render_make.calls()
              if method == "Page.navigate" and params.get("url") != "about:blank"]
    assert f"{proxy}/lesson/39" in loaded, loaded


def test_the_lesson_39_fit_run_uses_the_default_demo_and_predict_stages():
    # Both lessons use render_fit's default order: demo, then predict.
    fit = next(check for check in CHECKS if check.path == render_tool("fit"))
    entries = fit.invocations("http://127.0.0.1:9", Path("/out"))
    assert [entry[0] for entry in entries] == ["http://127.0.0.1:9/lesson/29",
                                               "http://127.0.0.1:9/lesson/39"]
    assert entries[0][2:] == ()
    assert entries[1][2:] == ()


def test_render_fit_measures_the_stages_it_is_given(devtools, tmp_path):
    port = devtools({DEMO_FIT: THROWS, PREDICT_FIT: PREDICT_FITS})
    proc = run(render_tool("fit"), "http://127.0.0.1:1/lesson/39", str(tmp_path / "predict.png"),
               "predict", port=port)
    assert_ends(proc, 0, "VERDICT: PASS")
    assert "800x480  predict Commit bottom = 480px  (max 480)" in proc.stdout
    evaluated = [params["expression"] for method, params in devtools.made[-1].settled()
                 if method == "Runtime.evaluate"]
    assert not any(DEMO_FIT in expression for expression in evaluated)


def _proxy_url(proc):
    """The render proxy the runner put in front of the console, from its own report."""
    found = re.search(r"behind a render proxy at (http://127\.0\.0\.1:\d+) \(process (\d+)\)",
                      proc.stdout)
    assert found, proc.stdout
    return found.group(1), int(found.group(2))


@pytest.mark.parametrize(
    "failing", ["", *(check.path.name for check in CHECKS)],
    ids=["all-pass", *(f"{check.name}-fails" for check in CHECKS)],
)
def test_make_render_check_runs_all_checks_and_reports_failure(render_make, console_url, failing):
    proc = render_make(FAILING_CHECK=failing)
    # The checks get the render proxy's address, never the console's own.
    proxy, pid = _proxy_url(proc)
    assert proxy != console_url
    assert proc.stdout.splitlines() == [
        f"Fenced the console behind a render proxy at {proxy} (process {pid}).",
        *(" ".join(("ran", check.path.name, *args[:1]))
          for check, args in _invocations(CHECKS, proxy)),
    ], (proc.stdout, proc.stderr)
    if failing:
        assert proc.returncode != 0
        assert f"{failing} exited with status 7" in proc.stderr
    else:
        assert proc.returncode == 0, proc.stderr
        assert proc.stderr == ""


@pytest.mark.parametrize("overrides, expected", [
    ({"has_chromium": False}, "Chromium executable not found"),
    ({"CHROMIUM_EXITS": "1"}, "Cannot reach Chromium DevTools"),
], ids=["chromium-missing", "chromium-exits-before-devtools"])
def test_make_render_check_fails_clearly_when_chromium_is_unreachable(
    render_make, overrides, expected
):
    proc = render_make(**overrides)
    assert proc.returncode != 0
    assert expected in proc.stderr, proc.stderr
    assert "ran " not in proc.stdout


def test_make_render_check_fails_clearly_when_console_is_unreachable(render_make, closed_port):
    proc = render_make(RENDER_URL=f"http://127.0.0.1:{closed_port}")
    assert proc.returncode != 0
    assert "Cannot reach the console" in proc.stderr, proc.stderr
    assert "ran " not in proc.stdout


def test_render_make_timeout_reports_case_name_and_elapsed_time(render_make):
    import inspect

    default_timeout = inspect.signature(render_make).parameters["timeout"].default
    assert default_timeout >= 60, f"full-check render_make bound too tight: {default_timeout}s"
    with pytest.raises(AssertionError) as failed:
        render_make(STALL_CHECK=CHECKS[0].path.name, timeout=1.0)
    message = str(failed.value)
    assert "test_render_make_timeout_reports_case_name_and_elapsed_time" in message, message
    assert re.search(r"after \d+\.\d+s", message), message
    assert "limit 1.0s" in message, message


# --- C49: a check run starts nothing and writes nothing on the console it measures ---------------


def _ran_urls(proc):
    return [line.split()[2] for line in proc.stdout.splitlines()
            if line.startswith("ran ") and len(line.split()) == 3]


def test_render_check_without_render_url_measures_a_scratch_console_not_the_kiosks(render_make):
    # The kiosk's own console (make run, port 8008) holds the learner's state and the radio. With
    # no RENDER_URL the check must measure a console it started itself, on another port.
    proc = render_make(RENDER_URL=None, PROBE_CONSOLE="1", timeout=120)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    urls = _ran_urls(proc)
    assert len(urls) == sum(bool(args) for _, args in _invocations(CHECKS)), proc.stdout
    origins = {url.split("/")[2] for url in urls}
    assert len(origins) == 1, urls
    host, port = origins.pop().split(":")
    assert host == "127.0.0.1"
    assert int(port) != LIVE_CONSOLE_PORT
    # The checks measured a real SIGINT 101 console, which is gone once the run ends.
    assert "console 200 True" in proc.stdout.splitlines(), proc.stdout
    with pytest.raises(OSError):
        with socket.create_connection(("127.0.0.1", int(port)), timeout=2):
            pass


def _load_render_check():
    import importlib.util
    spec = importlib.util.spec_from_file_location("render_check_under_test", CHECK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _capture_render_fixture(devtools, *, header=True, confirm_height=76, confirm_width=82,
                            law_height=72):
    reasons = set()

    def measure(url):
        calls = devtools.made[-1].calls

        def setting(storage, key):
            prefix = f"{storage}.setItem('{key}', "
            for method, params in reversed(calls):
                expr = params.get("expression", "")
                if method == "Runtime.evaluate" and expr.startswith(prefix):
                    return json.loads(expr[len(prefix):-1])
            return None

        def clicked_since_load(selector):
            target = f"document.querySelector('{selector}').click()"
            for method, params in reversed(calls):
                if method == "Page.navigate":
                    return False
                if method == "Runtime.evaluate" and params.get("expression") == target:
                    return True
            return False

        theme = setting("localStorage", "sigint101.theme")
        result = {"theme": theme, "width": 800, "height": 480, "back": True, "entry": True}
        if url.endswith("/operate/waterfall"):
            return {**result, "header": header, "capture": None}
        state = setting("sessionStorage", "capture-fixture-state")
        reason = setting("sessionStorage", "capture-fixture-reason")
        clips = json.loads(setting("sessionStorage", "capture-fixture-clips") or "[]")
        if reason:
            reasons.add((theme, reason))
        refused = bool(clips) and clicked_since_load("[data-capture-start]")
        confirming = bool(clips) and clicked_since_load("[data-capture-clips] li button")
        if refused:
            label = (
                "Capture storage is full: 25 MB capture quota"
                " Delete a saved clip to make room."
            )
        else:
            label = {"idle": "Ready to record", "recording": "Recording…",
                     "saving": "Saving…", "saved": "Capture saved"}.get(state, reason)
        confirm = {
            "inView": True,
            "meta": True,
            "prompt": True,
            "deleteInView": True,
            "deleteWidth": confirm_width,
            "deleteHeight": confirm_height,
            "keepInView": True,
            "keepWidth": confirm_width,
            "keepHeight": confirm_height,
            "noOverlap": True,
        } if confirming else None
        return {**result, "capture": {
            "state": label,
            "discard": state == "saving",
            "record": True,
            "stop": True,
            "law": True,
            "lawHeight": law_height,
            "status": True,
            "noOverlap": True,
            "clips": {
                "count": len(clips),
                "inView": True,
                "oneLine": True,
                "savedVisible": bool(clips) or state == "saved",
            },
            "confirm": confirm,
        }}

    port = devtools({"const law = pick('.capture__law')": measure})
    return run(render_tool("capture"), TEST_CONSOLE, port=port), reasons


def test_capture_render_checks_full_storage_refusals_in_every_theme(devtools):
    proc, reasons = _capture_render_fixture(devtools)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    for theme in ("dark", "sunlight", "red-night"):
        assert (theme, "Capture storage is full: 25 MB capture quota") in reasons
        assert (theme, "Capture storage is full: keep 64 MiB free") in reasons


def test_capture_render_fails_if_the_waterfall_header_does_not_fit(devtools):
    proc, _ = _capture_render_fixture(devtools, header=False)
    assert _verdicts(proc) == [
        f"VERDICT: FAIL - capture {theme}" for theme in ("dark", "sunlight", "red-night")
    ]
    assert proc.returncode == 1, (proc.stdout, proc.stderr)


@pytest.mark.parametrize("sizes", [
    pytest.param({"law_height": 64}, id="law-key"),
    pytest.param({"confirm_height": 64, "confirm_width": 64}, id="confirm-keys"),
])
def test_capture_render_accepts_keys_at_touch_floor(devtools, sizes):
    proc, _ = _capture_render_fixture(devtools, **sizes)
    assert _verdicts(proc) == [f"VERDICT: PASS - capture {theme}" for theme in THEMES], proc.stdout
    assert proc.returncode == 0, (proc.stdout, proc.stderr)


def test_capture_render_fails_if_a_confirm_button_is_under_touch_floor(devtools):
    proc, _ = _capture_render_fixture(devtools, confirm_height=63)
    assert _verdicts(proc) == [
        f"VERDICT: FAIL - capture {theme}" for theme in ("dark", "sunlight", "red-night")
    ]
    assert proc.returncode == 1, (proc.stdout, proc.stderr)


def test_the_scratch_console_keeps_its_state_in_its_own_folder_and_stops(tmp_path, strays):
    from urllib.request import urlopen
    render_check = _load_render_check()
    data = tmp_path / "console"
    with render_check.scratch_console(data) as url:
        assert int(url.rsplit(":", 1)[1]) != LIVE_CONSOLE_PORT
        with urlopen(f"{url}/operate/ism", timeout=10) as page:
            assert page.status == 200
        assert (data / "progress.db").is_file()
    with pytest.raises(OSError):
        urlopen(f"{url}/", timeout=2)


def _alive(pid):
    return _running(pid)


def test_render_check_stops_the_whole_browser_before_removing_its_profile(render_make, tmp_path):
    # A chromium wrapper that dies on the signal leaves its browser writing into the profile:
    # the check must stop that browser too, and only then remove the profile.
    pidfile = tmp_path / "browser.pid"
    try:
        proc = render_make(CHROMIUM_FORKS=str(pidfile))
        assert pidfile.is_file(), (proc.stdout, proc.stderr)
        pid = int(pidfile.read_text())
        assert not _alive(pid), "the browser outlived the render check"
        assert proc.returncode == 0, (proc.stdout, proc.stderr)
        assert "Traceback" not in proc.stderr, proc.stderr
        assert list(tmp_path.glob("sigint101-render-*")) == []
    finally:
        if pidfile.is_file() and _alive(int(pidfile.read_text())):
            os.kill(int(pidfile.read_text()), 9)


# The expression evaluator stays a manual tool and still has the same standalone fence checks.
API_TOOLS = (*CHECKS, Check(
    render_tool("eval"), "eval", ("/operate/ism",), False, target="/operate/ism", args=("1",)))
SHARED_MEASUREMENTS = {FIGURE_ESCAPE: FIGURE_ESCAPE_OK, DEMO_FIT: DEMO_FITS,
                       PREDICT_FIT: PREDICT_FITS, HOME: HOME_OK,
                       CARD: CARD_OK, OVERLAY: OVERLAY_OK}
LAYOUT_TOOLS = [tool for tool in CHECKS if tool.name in {"fit", "scroll"}]
TEST_CONSOLE = "http://127.0.0.1:9"


def _invocations(checks, console=TEST_CONSOLE):
    for check in checks:
        for args in check.invocations(console, Path()):
            yield check, args


def _run_tool(tool, output, port):
    args = tool.invocations(TEST_CONSOLE, output)[0]
    return run(tool.path, *args, port=port, fast=not tool.scratch)


@pytest.mark.parametrize("tool", API_TOOLS, ids=[tool.name for tool in API_TOOLS])
def test_every_render_tool_blocks_the_console_api_before_it_loads_a_page(devtools, tmp_path,
                                                                         tool):
    # A page's own polls (/api/<receiver>, /api/receptions, ...) start receivers and claim the
    # radio; the rack's and the lessons' posts write learner state. Blocking /api/* before the
    # first navigation keeps a check to layout alone.
    _run_tool(tool, tmp_path, devtools(SHARED_MEASUREMENTS))
    calls = devtools.made[-1].settled()
    methods = [method for method, _ in calls]
    assert "Page.navigate" in methods, methods
    first_load = methods.index("Page.navigate")
    blocks = [i for i, (method, params) in enumerate(calls)
              if method == "Network.setBlockedURLs" and "*/api/*" in params.get("urls", [])]
    assert blocks and blocks[0] < first_load, methods[:first_load]
    assert "Network.enable" in methods[:blocks[0]], methods[:first_load]
    # Nothing narrows the block afterwards: every later list still covers the whole API.
    for method, params in calls:
        if method == "Network.setBlockedURLs":
            assert "*/api/*" in params.get("urls", []), params


def _leaves_blank_before_closing(calls):
    """The last page a client navigated to is about:blank, reached before its connection closed.

    The /api/* block belongs to the DevTools session, so a page left loaded after the close
    polls the console again.
    """
    methods = [method for method, _ in calls]
    navigations = [i for i, (method, _) in enumerate(calls) if method == "Page.navigate"]
    assert navigations, methods
    last = navigations[-1]
    assert calls[last][1].get("url") == "about:blank", calls[last]
    assert "<closed>" in methods[last:], methods[last:]
    closed = last + methods[last:].index("<closed>")
    confirmed = [method for method, params in calls[last:closed]
                 if method == "Runtime.evaluate" and params.get("expression") == "location.href"]
    assert confirmed, "closed without waiting for about:blank"


@pytest.mark.parametrize("tool", API_TOOLS, ids=[tool.name for tool in API_TOOLS])
def test_every_render_tool_leaves_its_page_on_about_blank_before_it_closes(devtools, tmp_path,
                                                                           tool):
    _run_tool(tool, tmp_path, devtools(SHARED_MEASUREMENTS))
    _leaves_blank_before_closing(devtools.made[-1].settled())


def test_render_check_holds_its_own_api_block_across_every_check(render_make):
    # Between one tool's close and the next one's attach no tool's block exists. The runner's
    # own session blocks /api/* from before the first check until after the last.
    proc = render_make(MARK_CHECKS="1")
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    calls = render_make.calls()
    methods = [method for method, _ in calls]
    marks = [i for i, method in enumerate(methods) if method == "<mark>"]
    assert len(marks) == sum(1 for _ in _invocations(CHECKS)), methods
    blocks = [i for i, (method, params) in enumerate(calls)
              if method == "Network.setBlockedURLs" and "*/api/*" in params.get("urls", [])]
    assert blocks and blocks[0] < marks[0], methods
    assert "<closed>" not in methods[blocks[0]:marks[-1]], methods
    _leaves_blank_before_closing(calls)
    assert methods.index("<closed>", marks[-1]) > marks[-1]


def test_no_render_tool_sets_its_own_block_or_closes_devtools_itself():
    # The block and the about:blank teardown live in render_scroll.py alone. A tool that sets its
    # own blocked list replaces the shared one, and one that closes its socket skips the
    # teardown; a tool that drives a page without the shared client has no block at all.
    import re
    for path in sorted((REPO / "tools" / "render").glob("*.py")):
        if path == render_tool("scroll"):
            continue
        text = path.read_text(encoding="utf-8")
        assert "setBlockedURLs" not in text, f"{path.name} sets its own API block"
        for match in re.finditer(r"([\w.]+)\.(?:s|sock)\.close\(\)", text):
            # Only a client's own reader closes its socket, when DevTools has already hung up.
            assert match.group(1) == "self", f"{path.name} closes DevTools itself: {match[0]}"
        if "Page.navigate" in text:
            assert re.search(r"\b(?:connect|block_console_api)\(", text), \
                f"{path.name} loads pages without the shared block"


@pytest.mark.parametrize("tool", LAYOUT_TOOLS, ids=[tool.name for tool in LAYOUT_TOOLS])
def test_a_tool_whose_page_cannot_reach_about_blank_fails(devtools, tmp_path, tool):
    # The block must not end with a console page loaded. If about:blank cannot be reached the
    # check says so and fails, even when every layout verdict passed.
    proc = _run_tool(tool, tmp_path, devtools(SHARED_MEASUREMENTS, blank_fails=True))
    assert "VERDICT: PASS" in proc.stdout, proc.stdout
    assert proc.returncode != 0, (proc.stdout, proc.stderr)
    assert "about:blank" in proc.stderr, proc.stderr


def test_the_runner_keeps_its_block_until_chromium_has_stopped_when_blank_fails(render_make):
    # Chrome refuses both ways off the console page: the blank navigation and closing the target.
    proc = render_make(blank_fails=True, errors={"Target.closeTarget"}, MARK_STOP="1")
    assert proc.returncode != 0, (proc.stdout, proc.stderr)
    assert "about:blank" in proc.stderr, proc.stderr
    calls = render_make.calls()
    methods = [method for method, _ in calls]
    stopped = calls.index(("<mark>", {"name": "chromium-stopped"}))
    assert "<closed>" not in methods[:stopped], methods
    assert "<closed>" in methods[stopped:], methods


def test_a_page_that_cannot_reach_blank_is_closed_before_the_block_ends(render_make):
    # The fence after a refused blank navigation: the page target itself is closed, and the
    # session's close comes only once DevTools no longer lists it. The run still fails.
    proc = render_make(blank_fails=True, MARK_STOP="1")
    assert proc.returncode != 0, (proc.stdout, proc.stderr)
    calls = render_make.calls()
    methods = [method for method, _ in calls]
    closed_target = methods.index("Target.closeTarget")
    assert "<closed>" in methods[closed_target:], methods
    assert "<closed>" not in methods[methods.index("Network.setBlockedURLs"):closed_target]


@pytest.mark.parametrize("tool", API_TOOLS, ids=[tool.name for tool in API_TOOLS])
@pytest.mark.parametrize("refused", ["Network.enable", "Network.setBlockedURLs"])
def test_a_refused_api_block_stops_a_tool_before_it_loads_any_page(devtools, tmp_path, tool,
                                                                   refused):
    # Chrome answering the block setup with a protocol error must not read as a block in place.
    proc = _run_tool(tool, tmp_path, devtools(SHARED_MEASUREMENTS, errors={refused}))
    assert proc.returncode != 0, (proc.stdout, proc.stderr)
    loads = [params.get("url") for method, params in devtools.made[-1].settled()
             if method == "Page.navigate"]
    assert all(url == "about:blank" for url in loads), loads


@pytest.mark.parametrize("tool", LAYOUT_TOOLS, ids=[tool.name for tool in LAYOUT_TOOLS])
def test_a_devtools_protocol_error_fails_the_tool(devtools, tmp_path, tool):
    proc = _run_tool(tool, tmp_path, devtools(SHARED_MEASUREMENTS,
                                            errors={"Emulation.setDeviceMetricsOverride"}))
    assert proc.returncode != 0, (proc.stdout, proc.stderr)
    assert "Emulation.setDeviceMetricsOverride" in proc.stderr, proc.stderr


def test_both_devtools_clients_refuse_to_load_a_page_before_the_block_is_confirmed(
        devtools, monkeypatch):
    import importlib
    port = devtools({})
    fake = devtools.made[-1]
    monkeypatch.syspath_prepend(str(render_tool("scroll").parent))
    monkeypatch.setenv("CDP_PORT", str(port))
    scroll = importlib.import_module("render_scroll")
    fit = importlib.import_module("render_fit")
    monkeypatch.setattr(fit, "PORT", port)
    clients = [scroll.CDP(f"ws://127.0.0.1:{port}/devtools/browser/fake", port=port),
               fit.CDP(f"ws://127.0.0.1:{port}/devtools/page/fake")]
    for client in clients:
        with pytest.raises(RuntimeError, match="block"):
            client.call("Page.navigate", {"url": "http://127.0.0.1:9/lesson/1"})
        _socket = getattr(client, "s", None) or client.sock
        _socket.close()
    assert "Page.navigate" not in [method for method, _ in fake.calls]


@pytest.mark.parametrize("tool", API_TOOLS, ids=[tool.name for tool in API_TOOLS])
def test_a_tool_run_on_its_own_loads_its_pages_through_a_render_proxy(devtools, tmp_path, tool):
    # Run alone, a tool puts its own render proxy in front of the console it was given: the
    # browser never gets the console's own address.
    _run_tool(tool, tmp_path, devtools(SHARED_MEASUREMENTS))
    pages = [params["url"] for method, params in devtools.made[-1].settled()
             if method == "Page.navigate" and params.get("url") != "about:blank"]
    assert pages, "the tool loaded no page"
    for url in pages:
        assert not (url == TEST_CONSOLE or url.startswith(TEST_CONSOLE + "/")), url
        assert url.startswith("http://127.0.0.1:"), url


def test_neither_devtools_client_loads_a_console_page_directly(devtools, monkeypatch):
    # A blocked client still refuses a page that is not behind a render proxy.
    import importlib
    port = devtools({})
    monkeypatch.syspath_prepend(str(render_tool("scroll").parent))
    monkeypatch.setenv("CDP_PORT", str(port))
    monkeypatch.delenv("RENDER_FENCE", raising=False)
    scroll = importlib.import_module("render_scroll")
    fit = importlib.import_module("render_fit")
    monkeypatch.setattr(fit, "PORT", port)
    clients = [scroll.CDP(f"ws://127.0.0.1:{port}/devtools/browser/fake", port=port),
               fit.CDP(f"ws://127.0.0.1:{port}/devtools/page/fake")]
    for client in clients:
        client.blocked = True
        with pytest.raises(RuntimeError, match="render proxy"):
            client.call("Page.navigate", {"url": "http://127.0.0.1:9/lesson/1"})
        (getattr(client, "s", None) or client.sock).close()
    assert "Page.navigate" not in [method for method, _ in devtools.made[-1].settled()]


def _stubborn_group(tmp_path):
    """A leader that dies on SIGTERM and a child of its group that ignores it; (leader, pidfile)."""
    child_pid = tmp_path / "child.pid"
    child = tmp_path / "stubborn.py"
    child.write_text("import os, signal, sys, time\n"
                     "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                     "open(sys.argv[1], 'w').write(str(os.getpid()))\n"
                     "time.sleep(60)\n", encoding="utf-8")
    leader = subprocess.Popen(
        [sys.executable, "-c",
         "import subprocess, sys, time\n"
         "subprocess.Popen([sys.executable, sys.argv[1], sys.argv[2]])\n"
         "time.sleep(60)\n", str(child), str(child_pid)],
        start_new_session=True)
    for _ in range(200):
        if child_pid.is_file() and child_pid.read_text():
            break
        subprocess.run(["sleep", "0.05"])
    return leader, child_pid


@pytest.mark.parametrize("denied", ["enumeration", "stat-read"])
def test_an_unreadable_proc_never_counts_as_the_group_gone(tmp_path, monkeypatch, denied):
    # With /proc unreadable, a TERM-resistant child may still be running: stop_group must not
    # report the group stopped, and the run's live marker stays.
    render_check = _load_render_check()
    leader, child_pid = _stubborn_group(tmp_path)
    try:
        if denied == "enumeration":
            real_listdir = os.listdir
            monkeypatch.setattr(render_check.os, "listdir", lambda path: (
                _raise(PermissionError(13, "Permission denied"))() if str(path) == "/proc"
                else real_listdir(path)))
        else:
            monkeypatch.setattr(render_check, "_proc_stat",
                                _raise(PermissionError(13, "Permission denied")))
        try:
            confirmed = render_check.stop_group(leader, 0.3)
        except OSError:
            confirmed = None
        alive = []
        entry = render_check._launched(leader, "the stand-in", alive)
        assert render_check._stop(leader, 0.3, entry, alive) is False
        monkeypatch.undo()
        assert confirmed is not True
        assert alive == [entry]
        assert _running(int(child_pid.read_text())), "the child really is still running"
    finally:
        monkeypatch.undo()
        if leader.poll() is None:
            leader.kill()
            leader.wait()
        if child_pid.is_file() and _running(int(child_pid.read_text())):
            os.kill(int(child_pid.read_text()), 9)


def _pages_loaded_from(proxy, calls):
    """The path and query of every page loaded from the runner's render proxy."""
    pages = set()
    for method, params in calls:
        url = params.get("url", "") if method == "Page.navigate" else ""
        if url.startswith(proxy + "/") or url == proxy:
            pages.add(url[len(proxy):] or "/")
    return pages


def _coverage_problems(proc, calls, checks):
    """Check that every discovered tool navigates and its target pages are walked."""
    proxy, _ = _proxy_url(proc)
    sessions, problems = [], []
    for method, params in calls:
        if method == "<open>":
            sessions.append([])
        elif sessions:
            sessions[-1].append((method, params))
    tool_sessions = sessions[1:]     # the first session is the runner's own block
    expected = [check for check, _ in _invocations(checks)]
    if len(tool_sessions) != len(expected):
        problems.append(f"{len(tool_sessions)} checks started a DevTools session; "
                        f"discovered {len(expected)}: {[check.name for check in expected]}")
    for check, session in zip(expected, tool_sessions):
        urls = {params["url"] for method, params in session
                if method == "Page.navigate" and params.get("url") != "about:blank"}
        if not urls:
            problems.append(f"{check.name} navigated to no page")
        pages = _pages_loaded_from(proxy, session)
        if check.scratch:
            if pages:
                problems.append(f"{check.name} loaded the runner's console from a scratch check")
        else:
            if any(url != proxy and not url.startswith(proxy + "/") for url in urls):
                problems.append(f"{check.name} navigated outside the runner's proxy")
            for page in sorted(pages - (set(RENDER_CHECK_PAGES) & set(check.pages))):
                problems.append(f"{page} is not in the GET walk for {check.name}")
    return problems


def test_every_discovered_check_starts_and_its_pages_are_walked(render_make):
    # Real checks, real subprocesses and actual Page.navigate calls. The fake is Chromium.
    proc = render_make(real=[check.path for check in CHECKS], timeout=300)
    calls = render_make.calls()
    assert _coverage_problems(proc, calls, CHECKS) == [], (proc.stdout[-1500:],
                                                          proc.stderr[-1500:])
    assert len(_pages_loaded_from(_proxy_url(proc)[0], calls)) >= 10


def test_replay_check_is_discovered_and_its_pages_are_walked():
    replay = next((check for check in CHECKS if check.path == render_tool("replay")), None)
    assert replay is not None, "the replay check must be discovered"
    assert not replay.scratch
    assert set(replay.pages) == {"/operate/ism", "/lesson/10", "/logbook"}
    assert set(replay.pages) <= set(RENDER_CHECK_PAGES)


def test_replay_render_accepts_the_toggle_at_touch_floor(devtools):
    base = {"doc": [800, 480], "key": [64, 18], "controls": True, "captionFits": True}
    states = {
        "NO RADIO": {"border": "dashed"},
        "REPLAY": {"border": "double", "contrast": 7, "rows": 2, "marked": True,
                   "rowsFit": True, "caption": "REPLAY · fixture", "hidden": True},
        "LIVE": {"border": "solid", "rows": 2, "note": ""},
        "STARTING": {"border": "solid", "note": "the recording changed since it was listed",
                     "noteFits": True},
    }

    def measure_book(_url):
        calls = devtools.made[-1].calls
        prefix = "localStorage.setItem('sigint101.theme', "
        theme = next(json.loads(expr[len(prefix):-1]) for _, params in reversed(calls)
                     if (expr := params.get("expression", "")).startswith(prefix))
        html = calls[-1][1]["expression"]
        marks = ["REPLAY"] if "Not heard live yet" in html else ["STAMP", "REPLAY"]
        return {"theme": theme, "doc": [800, 480], "back": True, "scrolls": True,
                "legend": True, "fits": True, "marks": marks, "contrast": [7] * len(marks)}

    pages = {f"measureReplay({json.dumps(theme)}, {json.dumps(pill)},":
             {**base, **state, "theme": theme, "pill": pill}
             for theme in THEMES for pill, state in states.items()}
    pages["label.selectNodeContents(key)"] = {
        "text": "No recording on this kit yet", "disabled": True, "fits": True,
    }
    pages["const fragment = new DOMParser()"] = measure_book
    proc = run(render_tool("replay"), TEST_CONSOLE, port=devtools(pages))
    assert _verdicts(proc) == [
        f"VERDICT: PASS - {label} {theme}"
        for theme in THEMES
        for label in ("empty replay key", "replay M10", "replay rack", "replay logbook")
    ], proc.stdout
    assert proc.returncode == 0, (proc.stdout, proc.stderr)


def test_decoder_tune_check_is_discovered_and_walks_all_single_channel_decoders():
    check = next((c for c in CHECKS if c.path == render_tool("decoder_tune")), None)
    assert check is not None, "the decoder_tune check must be discovered"
    assert not check.scratch
    expected = {"/operate/ism", "/operate/aprs", "/operate/pager", "/operate/acars",
                "/operate/rds", "/operate/dmr", "/operate/sstv"}
    assert set(check.pages) == expected
    assert expected <= set(RENDER_CHECK_PAGES)


def test_decoder_tune_check_validates_pending_refusal_panel_height_and_non_hue_warning(monkeypatch):
    import importlib.util

    path = render_tool("decoder_tune")
    monkeypatch.syspath_prepend(str(path.parent))
    spec = importlib.util.spec_from_file_location("render_decoder_tune", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    base = {
        "doc": [800, 480],
        "back": True,
        "buttons": True,
        "replay": True,
        "dialFits": True,
        "captionFits": True,
        "stepFits": True,
        "logFits": True,
        "panelHeight": mod.MIN_PANEL_HEIGHT,
        "warnContrast": 6.0,
        "captionFontWeight": 400,
        "captionUnderlineStyle": "solid",
        "captionUnderline": False,
        "captionText": "the 2 m band",
    }
    assert mod._state_ok(base) is True
    assert mod._state_ok({**base, "panelHeight": mod.MIN_PANEL_HEIGHT - 1}) is False
    assert mod._state_ok({**base, "stepFits": False}) is False
    warned = {
        **base,
        "captionFontWeight": 700,
        "captionUnderline": True,
        "captionUnderlineStyle": "dashed",
        "captionText": "outside usual 144-148 MHz band",
    }
    assert mod._warn_distinct(base, warned) is True
    assert mod._warn_distinct(base, base) is False
    # MEASURE must exercise normal, warned, pending, and refused states.
    for state in ("normal", "warned", "pending", "refused"):
        assert state in mod.MEASURE


def test_make_render_check_picks_up_a_dropped_script(render_make):
    (render_make.screen / "render_extra.py").write_text(
        'RENDER_CHECK = {"name": "extra", "pages": ("/",), "scratch": False}\n'
        'import os, sys\n'
        'assert sys.argv[1] == os.environ["RENDER_FENCE"]\n'
        'print("ran the dropped check")\n',
        encoding="utf-8",
    )
    proc = render_make()
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert "ran the dropped check" in proc.stdout


def test_make_render_check_refuses_a_script_without_a_declaration(render_make):
    (render_make.screen / "render_undeclared.py").write_text(
        'raise AssertionError("the undeclared script ran")\n', encoding="utf-8",
    )
    proc = render_make()
    assert proc.returncode != 0, proc.stdout
    assert "render_undeclared.py" in proc.stderr and "RENDER_CHECK" in proc.stderr
    assert "the undeclared script ran" not in proc.stderr
    assert "Fenced the console" not in proc.stdout


@pytest.mark.parametrize("starts", [True, False], ids=["unwalked-page", "never-started"])
def test_a_discovered_check_is_measured_even_if_it_never_starts(render_make, starts):
    # One discovered tool is enough to exercise the coverage guard. Its declaration does not
    # excuse a navigation to a different page, or a clean exit without a DevTools session.
    for check in CHECKS:
        (render_make.screen / check.path.name).unlink()
    script = render_make.screen / "render_extra.py"
    body = (
        f"import sys\nsys.path.insert(0, {str(RENDER_DIR)!r})\n"
        "from render_scroll import connect, fence, leave_page\n"
        "browser = connect()\n"
        "try:\n"
        "    browser.call('Page.navigate', {'url': fence(f'{sys.argv[1]}/unwalked')})\n"
        "finally:\n"
        "    leave_page(browser)\n"
    ) if starts else "raise SystemExit(0)\n"
    script.write_text('RENDER_CHECK = {"name": "extra", "pages": ("/",), "scratch": False}\n'
                      + body, encoding="utf-8")
    proc = render_make()
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    problems = _coverage_problems(proc, render_make.calls(), discover_checks(render_make.screen))
    if starts:
        assert problems == ["/unwalked is not in the GET walk for extra"]
    else:
        assert problems == ["0 checks started a DevTools session; discovered 1: ['extra']"]


def _fake_browser(tmp_path):
    """A stand-in chromium: makes its profile, writes into it, and sleeps until killed."""
    pidfile = tmp_path / "chromium.pid"
    chromium = tmp_path / "chromium"
    chromium.write_text(
        f"#!{sys.executable}\n"
        "import os, sys, time\n"
        "from pathlib import Path\n"
        "profile = Path(next(a.split('=', 1)[1] for a in sys.argv\n"
        "                    if a.startswith('--user-data-dir=')))\n"
        "profile.mkdir()\n"
        "(profile / 'Default').write_text('in use')\n"
        f"Path({str(pidfile)!r}).write_text(str(os.getpid()))\n"
        "time.sleep(120)\n", encoding="utf-8")
    chromium.chmod(0o755)
    return chromium, pidfile


def _kill_fake_browser(pidfile):
    import contextlib
    if pidfile.is_file():
        pid = int(pidfile.read_text())
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, 9)
        with contextlib.suppress(ChildProcessError):
            os.waitpid(pid, 0)


def _runner_in_process(monkeypatch, tmp_path, console, chromium, *, real_block=False, **patches):
    """render_check with a stand-in browser, no real checks and no signal handlers installed.

    Without `real_block` the runner holds no DevTools session of its own.
    """
    import contextlib
    render_check = _load_render_check()
    monkeypatch.setenv("RENDER_URL", console)
    # main() adds loopback to these; the test's own values come back afterwards.
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setattr(render_check.shutil, "which",
                        lambda name: str(chromium) if name == "chromium" else None)
    monkeypatch.setattr(render_check, "chromium_port", lambda browser, profile: "1")
    if not real_block:
        monkeypatch.setattr(render_check, "api_block",
                            lambda port, problems, held: contextlib.nullcontext())
    monkeypatch.setattr(render_check, "run_checks", lambda console, port, output, checks: 0)
    monkeypatch.setattr(render_check, "BROWSER_STOP_S", 0.3)
    monkeypatch.setattr(render_check.signal, "signal", lambda *args: None)
    monkeypatch.setattr(render_check.tempfile, "tempdir", str(tmp_path))
    for name, value in patches.items():
        target, attr = (render_check.os, "killpg") if name == "killpg" else (render_check, name)
        monkeypatch.setattr(target, attr, value)
    return render_check


def _raise(error):
    def fail(*args):
        raise error
    return fail


@pytest.mark.parametrize("patch", [
    {"killpg": _raise(PermissionError(1, "Operation not permitted"))},
    {"_group_running": _raise(OSError(5, "cannot read /proc"))},
], ids=["signal-refused", "verify-fails"])
def test_an_unconfirmed_browser_stop_keeps_the_profile(tmp_path, monkeypatch, console_url, capsys,
                                                       patch):
    # From launch until its exit is verified the browser counts as running. A signal that
    # raises, or a check of the group that raises, leaves it unconfirmed: the profile stays.
    chromium, pidfile = _fake_browser(tmp_path)

    def checks_once_the_browser_is_up(console, port, output, checks):
        for _ in range(200):     # the stand-in has made its profile and is running
            if pidfile.is_file() and pidfile.read_text():
                break
            threading.Event().wait(0.05)
        return 0

    render_check = _runner_in_process(monkeypatch, tmp_path, console_url, chromium,
                                      run_checks=checks_once_the_browser_is_up, **patch)
    try:
        try:
            status = render_check.main()
        except SystemExit as stop:
            status = stop.code
        monkeypatch.undo()
        err = capsys.readouterr().err
        profiles = list(tmp_path.glob("sigint101-render-*/profile"))
        assert status not in (0, None), err
        assert len(profiles) == 1 and (profiles[0] / "Default").is_file(), err
        assert str(profiles[0].parent) in err, err
    finally:
        monkeypatch.undo()
        _kill_fake_browser(pidfile)


@pytest.fixture
def recording_console():
    """A target console that records every request it is sent."""
    hits = []

    class Console(BaseHTTPRequestHandler):
        def _answer(self):
            hits.append((self.command, self.path))
            self.send_response(200 if self.path == "/" or self.path.startswith("/api/") else 404)
            self.send_header("Content-Length", "0")
            self.end_headers()

        do_GET = do_POST = _answer

        def log_message(self, *args):
            pass

    with HTTPServer(("127.0.0.1", 0), Console) as server:
        worker = threading.Thread(target=server.serve_forever)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", hits
        finally:
            server.shutdown()
            worker.join()


def _writes_or_api(hits):
    """What reached the target that a render check must never send it: any API path, any write.

    The runner's own reachability check of RENDER_URL is a GET of / and does not count.
    """
    return [hit for hit in hits if hit[0] not in ("GET", "HEAD") or "/api" in hit[1]]


def _run_runner_in_thread(render_check):
    result = []
    runner = threading.Thread(target=lambda: result.append(render_check.main()), daemon=True)
    runner.start()
    return runner, result


def test_devtools_gone_before_blank_with_the_browser_alive_reaches_nothing_at_the_target(
        tmp_path, monkeypatch, recording_console, capsys):
    # Codex's D-121 scenario: DevTools drops the connection before the blank navigation finishes,
    # and the browser stays up. The page is still loaded and posts as soon as no session blocks
    # it, but it only ever had the render proxy's address, which refuses the API and writes.
    import contextlib
    console, hits = recording_console
    fake = FakeDevTools({}, drop_on_blank=True, polls=True)
    chromium, pidfile = _fake_browser(tmp_path)
    loaded = []

    def checks_leave_a_page_loaded(fenced, port, output, checks):
        loaded.append(fenced)
        fake.url = f"{fenced}/lesson/1"
        return 0

    render_check = _runner_in_process(
        monkeypatch, tmp_path, console, chromium, real_block=True,
        chromium_port=lambda browser, profile: str(fake.port),
        run_checks=checks_leave_a_page_loaded)
    try:
        runner, result = _run_runner_in_thread(render_check)
        runner.join(timeout=60)
        assert not runner.is_alive()
        # The page goes on polling after the run, at an address that no longer answers.
        threading.Event().wait(0.5)
        assert _writes_or_api(hits) == [], hits
        assert loaded and not loaded[0].startswith(console), loaded
        assert result == [1], capsys.readouterr().err
    finally:
        fake.browser_gone = True
        _kill_fake_browser(pidfile)
        with contextlib.suppress(OSError):
            fake.close()


def test_a_browser_that_will_not_stop_is_held_until_a_deadline_then_the_run_fails(
        tmp_path, monkeypatch, recording_console, capsys):
    # The page cannot reach about:blank, its target cannot be closed, and the browser group will
    # not stop. The runner holds its DevTools block a while, then gives up at the deadline:
    # the run fails and the unconfirmed profile is kept. Through all of it, and after, the
    # still-loaded page reaches nothing at the target, because it only has the proxy's address.
    import contextlib
    console, hits = recording_console
    fake = FakeDevTools({}, blank_fails=True, errors={"Target.closeTarget"}, polls=True)
    chromium, pidfile = _fake_browser(tmp_path)

    def checks_leave_a_page_loaded(fenced, port, output, checks):
        fake.url = f"{fenced}/lesson/1"
        return 0

    render_check = _runner_in_process(
        monkeypatch, tmp_path, console, chromium, real_block=True,
        killpg=lambda pgid, sig: None, HOLD_S=1.0,
        chromium_port=lambda browser, profile: str(fake.port),
        run_checks=checks_leave_a_page_loaded)
    try:
        runner, result = _run_runner_in_thread(render_check)
        runner.join(timeout=60)
        assert not runner.is_alive(), "the hold has no deadline"
        err = capsys.readouterr().err
        assert result == [1], err
        assert "holding" in err.lower() and "gave up" in err, err
        profiles = list(tmp_path.glob("sigint101-render-*/profile"))
        assert len(profiles) == 1 and (profiles[0] / "Default").is_file(), err
        assert "<closed>" in [method for method, _ in fake.settled()]
        threading.Event().wait(0.5)
        assert _writes_or_api(hits) == [], hits
    finally:
        fake.browser_gone = True
        _kill_fake_browser(pidfile)
        with contextlib.suppress(OSError):
            fake.close()


def test_render_check_keeps_the_profile_and_fails_when_the_browser_will_not_stop(
        tmp_path, monkeypatch, console_url, capsys):
    # A group that outlives SIGTERM and SIGKILL (here: signals that never land) may still be
    # writing into its profile. The run fails, says where the folder is, and leaves it.
    import contextlib
    render_check = _load_render_check()
    pidfile = tmp_path / "chromium.pid"
    chromium = tmp_path / "chromium"
    chromium.write_text(
        f"#!{sys.executable}\n"
        "import os, sys, time\n"
        "from pathlib import Path\n"
        "profile = Path(next(a.split('=', 1)[1] for a in sys.argv\n"
        "                    if a.startswith('--user-data-dir=')))\n"
        "profile.mkdir()\n"
        "(profile / 'Default').write_text('in use')\n"
        f"Path({str(pidfile)!r}).write_text(str(os.getpid()))\n"
        "time.sleep(60)\n", encoding="utf-8")
    chromium.chmod(0o755)
    monkeypatch.setenv("RENDER_URL", console_url)
    monkeypatch.setattr(render_check.shutil, "which",
                        lambda name: str(chromium) if name == "chromium" else None)
    monkeypatch.setattr(render_check, "chromium_port", lambda browser, profile: "1")
    monkeypatch.setattr(render_check, "api_block",
                        lambda port, problems, held: contextlib.nullcontext())
    monkeypatch.setattr(render_check, "run_checks", lambda console, port, output, checks: 0)
    monkeypatch.setattr(render_check, "BROWSER_STOP_S", 0.3)
    monkeypatch.setattr(render_check.signal, "signal", lambda *args: None)
    monkeypatch.setattr(render_check.tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(render_check.os, "killpg", lambda pgid, sig: None)
    try:
        try:
            status = render_check.main()
        except SystemExit as stop:
            status = stop.code
        monkeypatch.undo()
        err = capsys.readouterr().err
        profiles = list(tmp_path.glob("sigint101-render-*/profile"))
        assert status not in (0, None), err
        assert len(profiles) == 1 and (profiles[0] / "Default").is_file(), err
        assert str(profiles[0].parent) in err, err
    finally:
        monkeypatch.undo()
        if pidfile.is_file():
            pid = int(pidfile.read_text())
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, 9)
            with contextlib.suppress(ChildProcessError):
                os.waitpid(pid, 0)


def _running(pid):
    """Whether a process is alive; an exited one awaiting its reaper counts as gone."""
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except (OSError, IndexError):
        return False
    return state != "Z"


def _cmdline(pid):
    try:
        return Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(
            "utf-8", "replace")
    except OSError:
        return ""


def _strays(root):
    """Running processes of this test: every one whose command line names its own tmp folder.

    A test's scratch console, browser and wrapper all carry their folder under the test's
    tmp_path (their data folder, profile or script), which no other process names.
    """
    mine = str(root)
    return [int(entry) for entry in os.listdir("/proc")
            if entry.isdigit() and int(entry) != os.getpid()
            and mine in _cmdline(entry) and _running(int(entry))]


def _stop_strays(root):
    """Kill, by PID, every process of this test that is still running; return what it found.

    Each PID is checked against the test's folder again just before the signal, so a number
    reused by another process in between is never signalled.
    """
    found = []
    for pid in _strays(root):
        command = _cmdline(pid)
        if str(root) in command:
            found.append((pid, command))
            try:
                os.kill(pid, 9)
            except ProcessLookupError:
                pass
    for _ in range(200):
        if not any(_running(pid) for pid, _ in found):
            break
        subprocess.run(["sleep", "0.05"])
    return found


@pytest.fixture
def strays(tmp_path):
    """Whatever a test leaves running under its tmp folder (a failing run's console) is stopped."""
    yield
    _stop_strays(tmp_path)


def _signal_scenario(render_make, tmp_path, sig, swept):
    """Start the runner with a scratch console and a forking browser, signal it, check the rest.

    Whatever the outcome, its `finally` stops every process the run left, by PID, and records
    them in `swept`.
    """
    import signal as signals
    pidfile = tmp_path / "browser.pid"
    check = render_make.start(RENDER_URL=None, CHROMIUM_FORKS=str(pidfile),
                              STALL_CHECK=render_tool("fit").name)
    try:
        line, started = "", ""
        while not line.startswith("ran "):
            line = check.stdout.readline()
            assert line, check.stderr.read()
            if line.startswith("Started a scratch console"):
                started = line
        console = line.split()[2].rsplit("/", 2)[0]
        port = int(console.rsplit(":", 1)[1])
        # The runner names the console's process, so whoever is left with it can stop it.
        server = re.search(r"\(process (\d+)\)", started)
        assert server, started
        server = int(server.group(1))
        assert "render_console.py" in _cmdline(server) and str(tmp_path) in _cmdline(server)
        check.send_signal(getattr(signals, sig))
        check.wait(timeout=60)
        assert check.returncode != 0
        browser = int(pidfile.read_text())
        wrapper = int(Path(str(pidfile) + ".wrapper").read_text())
        assert not _running(browser), "the browser outlived the check"
        assert not _running(wrapper), "the chromium wrapper outlived the check"
        assert not _running(server), "the scratch console outlived the check"
        with pytest.raises(OSError):
            socket.create_connection(("127.0.0.1", port), timeout=2).close()
        assert list(tmp_path.glob("sigint101-render-*")) == []
    finally:
        if check.poll() is None:
            check.kill()
            check.wait()
        check.stdout.close()
        check.stderr.close()
        swept.extend(_stop_strays(tmp_path))


@pytest.mark.parametrize("sig", ["SIGHUP", "SIGINT", "SIGTERM"])
def test_a_signal_to_the_check_stops_the_scratch_console_and_the_whole_browser(render_make,
                                                                              tmp_path, sig):
    # An ssh drop (SIGHUP), Ctrl-C (SIGINT) or a kill (SIGTERM) reaches only the runner: the
    # console and Chromium run in sessions of their own. The runner must stop both on the way out.
    swept = []
    _signal_scenario(render_make, tmp_path, sig, swept)
    assert swept == [], f"the check left these running: {swept}"


def test_a_failing_signal_test_still_leaves_no_console_running(render_make, tmp_path):
    # A fail-first run is the signal test against a check that does not stop its children. Here
    # that check is this one with its signal handlers and parent-death signals taken out: the
    # test must fail, and must still leave none of the run's processes, the console above all.
    real = CHECK.read_text(encoding="utf-8")
    broken = real
    for old, new in [
        ("HERE = Path(__file__).resolve().parent", f"HERE = Path({str(CHECK.parent)!r})"),
        ("        signal.signal(sig, _stop_on_signal)", "        pass  # no handler"),
        ("preexec_fn=_die_with_parent()", "preexec_fn=None"),
    ]:
        assert old in broken, old
        broken = broken.replace(old, new)
    runner = tmp_path / "tools" / "render" / "render_check.py"
    runner.unlink()
    runner.write_text(broken, encoding="utf-8")
    swept = []
    with pytest.raises(AssertionError):
        _signal_scenario(render_make, tmp_path, "SIGHUP", swept)
    assert any("render_console.py" in command for _, command in swept), swept
    assert _strays(tmp_path) == []


def test_stop_group_signals_the_group_only_while_its_leader_is_unreaped(tmp_path, monkeypatch):
    # The repo's rule (C42): once the leader is reaped its number can be reused, so the group is
    # swept of survivors first and the leader reaped last. A wrapper that dies on SIGTERM leaves a
    # child that ignores it; that child must still be gone when stop_group returns.
    render_check = _load_render_check()
    child_pid = tmp_path / "child.pid"
    child = tmp_path / "stubborn.py"
    child.write_text("import os, signal, sys, time\n"
                     "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
                     "open(sys.argv[1], 'w').write(str(os.getpid()))\n"
                     "time.sleep(60)\n", encoding="utf-8")
    leader = subprocess.Popen(
        [sys.executable, "-c",
         "import subprocess, sys, time\n"
         "subprocess.Popen([sys.executable, sys.argv[1], sys.argv[2]])\n"
         "time.sleep(60)\n", str(child), str(child_pid)],
        start_new_session=True)
    try:
        for _ in range(200):
            if child_pid.is_file() and child_pid.read_text():
                break
            subprocess.run(["sleep", "0.05"])
        signalled = []
        real_killpg = os.killpg

        def killpg(pgid, sig):
            signalled.append((sig, leader.returncode))
            return real_killpg(pgid, sig)

        monkeypatch.setattr(render_check.os, "killpg", killpg)
        render_check.stop_group(leader, 0.5)
        monkeypatch.undo()
        assert leader.returncode is not None, "the leader was never reaped"
        assert signalled, "the group was never signalled"
        assert all(code is None for _, code in signalled), signalled
        assert not _running(int(child_pid.read_text())), "a survivor outlived stop_group"
    finally:
        if leader.poll() is None:
            leader.kill()
            leader.wait()
        if child_pid.is_file() and _running(int(child_pid.read_text())):
            os.kill(int(child_pid.read_text()), 9)


def _listening_addresses(port):
    """The local addresses a socket is listening on at this port, from /proc/net/tcp{,6}."""
    found = []
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        for row in Path(table).read_text().splitlines()[1:]:
            local, state = row.split()[1], row.split()[3]
            address, hexport = local.rsplit(":", 1)
            if int(hexport, 16) == port and state == "0A":
                found.append(address)
    return found


def test_the_scratch_console_listens_on_loopback_only_and_has_no_radio(tmp_path, strays):
    from urllib.request import urlopen
    render_check = _load_render_check()
    with render_check.scratch_console(tmp_path / "console") as url:
        port = int(url.rsplit(":", 1)[1])
        assert _listening_addresses(port) == ["0100007F"]
        with urlopen(f"{url}/api/hardware", timeout=10) as reply:
            radio = json.load(reply)
    assert radio["present"] is False and radio["state"] == "absent", radio
    assert "render check" in radio["detail"], radio


def _rack_status_target():
    # Non-size scenarios need a valid status key with either set of shell tokens.
    css = (REPO / "sigint101" / "static" / "app.css").read_text(encoding="utf-8")
    app = re.search(r"^\.app\s*\{([^{}]*)\}", css, re.M)
    assert app is not None, "missing standalone .app rule"
    tokens = {name: int(px) for name, px in re.findall(r"(--bar-h|--touch):\s*(\d+)px\b", app[1])}
    return [tokens["--touch"], tokens["--bar-h"] - 3]


LOGBOOK_FITS = {"back": True, "doc": [800, 480], "scrolls": True, "lastVisible": True,
                "contrast": [8, 9], "differentMarks": True, "meteorBadge": True}
RACK_FITS = {"doc": [800, 480], "visible": True, "stripVisible": True}
THEMES = ("dark", "sunlight", "red-night")


@pytest.mark.parametrize("defect, send_size", [
    *(pytest.param(defect, [76, 72], id=str(defect)) for defect in (
        None, "notice", "refusal", "commit", "narration", "hidden send", "rack legal", "try legal",
        "rack law link", "try law link", "rack destination", "try destination",
    )),
    pytest.param(None, [64, 64], id="send-keys-at-touch-floor"),
])
def test_lora_render_checks_send_and_notice_in_all_themes(devtools, defect, send_size):
    answers = {
        f"measureLoRa({json.dumps(theme)}": {
            "theme": theme, "doc": [800, 480], "send": send_size,
            "visible": not (defect == "notice" and theme == "red-night"), "shapes": True,
            "refusalVisible": not (defect == "refusal" and theme == "red-night"),
            "legalVisible": not (defect == "rack legal" and theme == "red-night"),
            "legalLink": not (defect == "rack law link" and theme == "red-night"),
            "destinationSend": not (defect == "rack destination" and theme == "red-night"),
        }
        for theme in THEMES
    }
    for theme in THEMES:
        answers[f"measurePredict({json.dumps(theme)}"] = {
            "theme": theme, "doc": [800, 480], "sealed": True,
            "fits": not (defect == "commit" and theme == "red-night"),
        }
        answers[f"measureTry({json.dumps(theme)}"] = {
            "theme": theme, "doc": [800, 480], "send": send_size,
            "visible": True, "refusalVisible": True, "shapes": True,
            "narrationFits": not (defect == "narration" and theme == "red-night"),
            "explicitSendOnly": not (defect == "hidden send" and theme == "red-night"),
            "legalVisible": not (defect == "try legal" and theme == "red-night"),
            "legalLink": not (defect == "try law link" and theme == "red-night"),
            "destinationSend": not (defect == "try destination" and theme == "red-night"),
        }
    proc = run(render_tool("lora"), "http://127.0.0.1:9", port=devtools(answers))
    assert proc.returncode == int(defect is not None), (proc.stdout, proc.stderr)
    assert _verdicts(proc) == [
        f"VERDICT: {'FAIL' if defect in breakages and theme == 'red-night' else 'PASS'}"
        f" - {label} {theme}"
        for theme in THEMES
        for label, breakages in (("LoRa rack", {"notice", "refusal", "rack legal", "rack law link",
                                              "rack destination"}),
                                 ("M28 Predict", {"commit"}),
                                 ("M28 Try", {"narration", "hidden send", "try legal",
                                              "try law link", "try destination"}))
    ]


def _logbook_pages(*, rack_defect=None, logbook_defect=None):
    pages = {}
    target = _rack_status_target()
    for theme in THEMES:
        rack = {**RACK_FITS, "theme": theme, "target": target}
        logbook = {**LOGBOOK_FITS, "theme": theme}
        if theme == "red-night":
            rack.update(rack_defect or {})
            logbook.update(logbook_defect or {})
        pages[f"measureRack({json.dumps(theme)})"] = rack
        pages[f"measureLogbook({json.dumps(theme)})"] = logbook
    return pages


def test_logbook_render_checks_all_three_themes(devtools):
    port = devtools(_logbook_pages())
    proc = run(render_tool("logbook"), "http://127.0.0.1:9", port=port)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert _verdicts(proc) == ["VERDICT: PASS - rack dark",
                               "VERDICT: PASS - logbook dark",
                               "VERDICT: PASS - rack sunlight",
                               "VERDICT: PASS - logbook sunlight",
                               "VERDICT: PASS - rack red-night",
                               "VERDICT: PASS - logbook red-night"]


def test_logbook_render_accepts_log_key_at_status_bar_floor(devtools):
    port = devtools(_logbook_pages(rack_defect={"target": [64, 53]}))
    proc = run(render_tool("logbook"), TEST_CONSOLE, port=port)
    assert "VERDICT: PASS - rack red-night" in _verdicts(proc), proc.stdout
    assert proc.returncode == 0, (proc.stdout, proc.stderr)


@pytest.mark.parametrize("defect", [
    {"back": False}, {"doc": [801, 480]}, {"doc": [800, 481]}, {"scrolls": False},
    {"lastVisible": False}, {"contrast": [4.49, 9]}, {"differentMarks": False},
    {"meteorBadge": False}, {"theme": "dark"},
])
def test_logbook_verdict_fails_when_a_later_theme_does_not_fit(devtools, defect):
    port = devtools(_logbook_pages(logbook_defect=defect))
    proc = run(render_tool("logbook"), "http://127.0.0.1:9", port=port)
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    assert _verdicts(proc)[-1] == "VERDICT: FAIL - logbook red-night"


def test_logbook_render_refuses_an_undersized_rack_log_key(devtools):
    port = devtools(_logbook_pages(rack_defect={"target": [76, 52]}))
    proc = run(render_tool("logbook"), "http://127.0.0.1:9", port=port)
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    assert "VERDICT: FAIL - rack red-night" in _verdicts(proc)


@pytest.mark.parametrize("defect", [{"stripVisible": False}, {"doc": [800, 481]}])
def test_rack_render_fails_if_the_later_theme_overflows_or_blocks_the_strip(devtools, defect):
    port = devtools(_logbook_pages(rack_defect=defect))
    proc = run(render_tool("logbook"), "http://127.0.0.1:9", port=port)
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    assert _verdicts(proc)[-2:] == ["VERDICT: FAIL - rack red-night",
                                   "VERDICT: PASS - logbook red-night"]


CARD_SORT_FITS = {
    "doc": [800, 480],
    "back": True,
    "choicesFit": True,
    "choiceHeights": [80, 80, 80],
    "footerFit": True,
    "feedbackFits": True,
    "maxFeedbackLines": 2,
    "cardScrolls": False,
    "worstDelta": 0,
    "introFontPx": 18,
    "deckSize": 12,
    "cardsChecked": 12,
    "missesChecked": 12,
}
LAW_FITS = {
    "doc": [800, 480],
    "back": True,
    "scrolls": True,
    "lastVisible": True,
    "sections": 8,
}


def _card_sort_pages(*, sort_defect=None, law_defect=None):
    pages = {}
    for theme in THEMES:
        sort = {**CARD_SORT_FITS, "theme": theme}
        law = {**LAW_FITS, "theme": theme}
        if theme == "red-night":
            sort.update(sort_defect or {})
            law.update(law_defect or {})
        pages[f"measureCardSort({json.dumps(theme)})"] = sort
        pages[f"measureLaw({json.dumps(theme)})"] = law
    return pages


def test_card_sort_render_checks_card_screen_and_law_in_all_three_themes(devtools):
    port = devtools(_card_sort_pages())
    proc = run(render_tool("card_sort"), "http://127.0.0.1:9", port=port)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert _verdicts(proc) == [
        "VERDICT: PASS - card-sort dark",
        "VERDICT: PASS - law dark",
        "VERDICT: PASS - card-sort sunlight",
        "VERDICT: PASS - law sunlight",
        "VERDICT: PASS - card-sort red-night",
        "VERDICT: PASS - law red-night",
    ]


def test_card_sort_render_accepts_choices_at_touch_floor(devtools):
    port = devtools(_card_sort_pages(sort_defect={"choiceHeights": [64, 64, 64]}))
    proc = run(render_tool("card_sort"), TEST_CONSOLE, port=port)
    assert "VERDICT: PASS - card-sort red-night" in _verdicts(proc), proc.stdout
    assert proc.returncode == 0, (proc.stdout, proc.stderr)


@pytest.mark.parametrize("defect", [
    {"back": False},
    {"doc": [801, 480]},
    {"doc": [800, 481]},
    {"choicesFit": False},
    pytest.param({"choiceHeights": [80, 63, 80]}, id="choice-below-touch-floor"),
    {"footerFit": False},
    {"feedbackFits": False},
    {"cardScrolls": True},
    {"worstDelta": 1},
    {"introFontPx": 14},
    {"theme": "dark"},
])
def test_card_sort_render_fails_when_card_screen_overflows_or_shrinks_buttons(devtools, defect):
    port = devtools(_card_sort_pages(sort_defect=defect))
    proc = run(render_tool("card_sort"), "http://127.0.0.1:9", port=port)
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    assert _verdicts(proc)[-2:] == [
        "VERDICT: FAIL - card-sort red-night",
        "VERDICT: PASS - law red-night",
    ]


@pytest.mark.parametrize("defect", [
    {"back": False},
    {"doc": [800, 481]},
    {"scrolls": False},
    {"lastVisible": False},
    {"sections": 0},
    {"theme": "dark"},
])
def test_card_sort_render_fails_when_law_page_does_not_scroll_or_drops_back(devtools, defect):
    port = devtools(_card_sort_pages(law_defect=defect))
    proc = run(render_tool("card_sort"), "http://127.0.0.1:9", port=port)
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    assert _verdicts(proc)[-1] == "VERDICT: FAIL - law red-night"


def test_card_sort_render_stubs_fetch_before_clicking_so_no_answers_post():
    # F4: executing measureCardSort against a live console must never POST /api/sort writes into
    # the learner's progress.db. Run the actual CARD_SORT JS under node with a click handler that
    # calls window.fetch and assert zero fetches reach the server.
    node = shutil.which("node")
    assert node, "node is required to test the CARD_SORT browser snippet"
    import ast
    tree = ast.parse(render_tool("card_sort").read_text(encoding="utf-8"))
    snippet = next(
        node_.value.value
        for node_ in tree.body
        if isinstance(node_, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "CARD_SORT" for t in node_.targets)
    )
    harness = f"""
const assert = require("node:assert/strict");
let fetchCalls = 0;
const origFetch = () => {{ fetchCalls += 1; return Promise.resolve({{ ok: true }}); }};
const rect = (h = 80) => ({{
  width: 100, height: h, left: 10, top: 10, right: 110, bottom: 10 + h,
}});
const makeEl = (h = 80) => ({{
  hidden: false, disabled: false, scrollWidth: 100, clientWidth: 100,
  scrollHeight: h, clientHeight: h,
  getBoundingClientRect: () => rect(h),
  click() {{}},
}});
const fb = makeEl(40);
fb.firstElementChild = makeEl(40);
const card = makeEl(140);
const prevBtn = Object.assign(makeEl(76), {{ disabled: true }});
const nextBtn = Object.assign(makeEl(76), {{ disabled: true }});
const choices = ["legal", "illegal", "depends"].map(key => {{
  const el = makeEl(80);
  el.getAttribute = name => name === "data-sort-choice" ? key : null;
  el.click = () => {{ globalThis.window.fetch("/api/sort?lesson_id=5", {{ method: "POST" }}); }};
  return el;
}});
const footBtns = [prevBtn, nextBtn];
const deck = {{
  textContent: JSON.stringify([{{ key: "one", text: "One card", answer: "legal" }}]),
}};
const text = {{ textContent: "One card" }};
const panel = {{
  hidden: false,
  querySelectorAll(sel) {{
    if (sel === "[data-sort-choice]") return choices;
    if (sel.includes(".stage-foot")) return footBtns;
    return [];
  }},
  querySelector(sel) {{
    if (sel === ".sort-card") return card;
    if (sel === "[data-sort-feedback]") return fb;
    if (sel === "[data-sort-prev]") return prevBtn;
    if (sel === "[data-sort-next]") return nextBtn;
    if (sel === "[data-sort-intro]") return makeEl(22);
    if (sel === "[data-sort-deck]") return deck;
    if (sel === "[data-sort-text]") return text;
    return null;
  }},
}};
globalThis.window = {{ fetch: origFetch }};
globalThis.fetch = origFetch;
globalThis.innerWidth = 800;
globalThis.innerHeight = 480;
globalThis.getComputedStyle = () => ({{
  overflowX: "visible", overflowY: "visible", fontSize: "18px", lineHeight: "20px",
}});
globalThis.document = {{
  documentElement: {{ scrollWidth: 800, scrollHeight: 480 }},
  querySelector(sel) {{
    if (sel === ".app") return {{ dataset: {{ theme: "dark" }} }};
    if (sel === ".btn-back") return makeEl(76);
    if (sel.includes("data-sort-panel")) return panel;
    return null;
  }},
  querySelectorAll(sel) {{
    if (sel === ".stage-panel") return [panel];
    return [];
  }},
}};
{snippet}
const result = measureCardSort("dark");
assert.equal(result.cardsChecked, 1);
assert.equal(fetchCalls, 0, "measureCardSort posted to fetch instead of stubbing it first");
assert.equal(globalThis.window.fetch, origFetch, "window.fetch should be restored afterwards");
"""
    proc = subprocess.run([node, "-e", harness], capture_output=True, text=True, timeout=15)
    assert proc.returncode == 0, proc.stdout + proc.stderr


# --- C60: the card-sort check walks the whole deck and measures every card's miss --------------


def _page_snippet(script, name):
    """A tool's in-page JavaScript, the string constant `name` of `script`, as the page runs it."""
    import ast
    tree = ast.parse(script.read_text(encoding="utf-8"))
    return next(node_.value.value for node_ in tree.body
                if isinstance(node_, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == name for t in node_.targets))


def _run_page_snippet(harness):
    """Run a page snippet in node over a fake DOM; the JSON the harness prints last."""
    node = shutil.which("node")
    assert node, "node is required to run the render checks' page snippets"
    proc = subprocess.run([node, "-e", harness], capture_output=True, text=True, timeout=15)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


# A page with M5's card sort, as far as measureCardSort sees it: a deck of `size` cards, card
# steps that may break, and one card whose miss feedback may push the card past its box.
CARD_SORT_PAGE = """
const SIZE = {size}, BREAKS_AFTER = {breaks}, DISABLES_AFTER = {disables}, MISS_ON = {miss_on};
const BAD_LIST_VERDICTS = {bad_list_verdicts}, THREE_LINES_ON = {three_lines_on};
const deck = Array.from({{ length: SIZE }}, (_, i) => ({{
  key: "card-" + i, text: "Situation number " + i,
  answer: i === 0 ? ["legal", "depends"] : ["legal", "illegal", "depends"][i % 3],
}}));
let current = 0;
let picked = null;
const rect = (h, top = 10) => ({{
  width: 100, height: h, left: 10, top, right: 110, bottom: top + h,
}});
const box = (h, top) => ({{
  hidden: false, disabled: false, scrollWidth: 100, clientWidth: 100,
  scrollHeight: h, clientHeight: h, getBoundingClientRect: () => rect(h, top),
}});
// Object.assign would copy a getter's value once; the page's state changes as the check taps.
const extend = (base, more) => Object.defineProperties(base,
                                                       Object.getOwnPropertyDescriptors(more));
function missed() {{
  if (picked === null) return false;
  const accepted = [].concat(deck[current].answer).includes(picked);
  return BAD_LIST_VERDICTS && current === 0 ? accepted : !accepted;
}}
const classes = new Set();
const fb = extend(box(40, 200), {{
  hidden: true, classList: {{ contains: name => classes.has(name) }},
  firstElementChild: {{ getBoundingClientRect: () => rect(THREE_LINES_ON === current ? 60 : 40) }},
}});
const tag = {{
  get textContent() {{ return picked === null ? "" : (missed() ? "Missed" : "Right"); }},
}};
const text = {{ get textContent() {{ return deck[current].text; }} }};
const card = extend(box(140, 60), {{
  get scrollHeight() {{ return MISS_ON === current && missed() ? 152 : 140; }},
}});
function show(choice) {{
  picked = choice;
  fb.hidden = false;
  classes.clear();
  classes.add(missed() ? "verdict--miss" : "verdict--hit");
}}
const choices = ["legal", "illegal", "depends"].map(key => extend(box(80, 300), {{
  getAttribute: name => (name === "data-sort-choice" ? key : null),
  click() {{ show(key); }},
}}));
const prevBtn = extend(box(76, 400), {{
  get disabled() {{ return current <= 0; }},
  click() {{ if (current > 0) {{ current -= 1; picked = null; fb.hidden = true; }} }},
}});
const nextBtn = extend(box(76, 400), {{
  get disabled() {{
    return current >= SIZE - 1 || (DISABLES_AFTER !== null && current >= DISABLES_AFTER);
  }},
  click() {{
    if (BREAKS_AFTER !== null && current >= BREAKS_AFTER) return;
    if (current < SIZE - 1) {{ current += 1; picked = null; fb.hidden = true; }}
  }},
}});
const panel = {{
  hidden: false,
  querySelectorAll(sel) {{
    if (sel === "[data-sort-choice]") return choices;
    if (sel.includes(".stage-foot")) return [prevBtn, nextBtn];
    return [];
  }},
  querySelector(sel) {{
    if (sel === ".sort-card") return card;
    if (sel === "[data-sort-feedback]") return fb;
    if (sel === "[data-sort-tag]") return tag;
    if (sel === "[data-sort-text]") return text;
    if (sel === "[data-sort-deck]") return {{ textContent: JSON.stringify(deck) }};
    if (sel === "[data-sort-prev]") return prevBtn;
    if (sel === "[data-sort-next]") return nextBtn;
    if (sel === "[data-sort-intro]") return box(22, 50);
    return null;
  }},
}};
globalThis.window = {{ fetch: () => Promise.resolve({{ ok: true }}) }};
globalThis.innerWidth = 800;
globalThis.innerHeight = 480;
globalThis.getComputedStyle = () => ({{
  overflowX: "visible", overflowY: "visible", fontSize: "18px", lineHeight: "20px",
}});
globalThis.document = {{
  documentElement: {{ scrollWidth: 800, scrollHeight: 480 }},
  querySelector(sel) {{
    if (sel === ".app") return {{ dataset: {{ theme: "dark" }} }};
    if (sel === ".btn-back") return box(76, 0);
    if (sel.includes("data-sort-panel")) return panel;
    return null;
  }},
  querySelectorAll(sel) {{ return sel === ".stage-panel" ? [panel] : []; }},
}};
{snippet}
console.log(JSON.stringify(measureCardSort("dark")));
"""


def _card_sort_measure(size=12, *, breaks=None, disables=None, miss_on=None,
                       bad_list_verdicts=False, three_lines_on=None):
    js = lambda value: "null" if value is None else json.dumps(value)  # noqa: E731
    harness = CARD_SORT_PAGE.format(size=size, breaks=js(breaks), disables=js(disables),
                                    miss_on=js(miss_on),
                                    bad_list_verdicts=js(bad_list_verdicts),
                                    three_lines_on=js(three_lines_on),
                                    snippet=_page_snippet(render_tool("card_sort"), "CARD_SORT"))
    return _run_page_snippet(harness)


def _card_sort_verdicts(devtools, measured):
    pages = _card_sort_pages()
    for theme in THEMES:
        pages[f"measureCardSort({json.dumps(theme)})"] = {**measured, "theme": theme}
    proc = run(render_tool("card_sort"), "http://127.0.0.1:9", port=devtools(pages))
    return proc, [line for line in _verdicts(proc) if "card-sort" in line]


def test_card_sort_render_walks_every_card_and_sees_each_ones_miss(devtools):
    measured = _card_sort_measure()
    assert (measured["deckSize"], measured["cardsChecked"], measured["missesChecked"]) == \
        (12, 12, 12), measured
    proc, verdicts = _card_sort_verdicts(devtools, measured)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert verdicts == [f"VERDICT: PASS - card-sort {theme}" for theme in THEMES]


def test_card_sort_render_does_not_count_accepted_list_choices_as_misses(devtools):
    measured = _card_sort_measure(bad_list_verdicts=True)
    assert measured["missesChecked"] == 11, measured
    proc, verdicts = _card_sort_verdicts(devtools, measured)
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    assert verdicts == [f"VERDICT: FAIL - card-sort {theme}" for theme in THEMES]


def test_card_sort_render_fails_when_feedback_takes_three_lines_without_overflow(devtools):
    measured = _card_sort_measure(three_lines_on=0)
    assert measured["worstDelta"] == 0 and measured["maxFeedbackLines"] == 3, measured
    proc, verdicts = _card_sort_verdicts(devtools, measured)
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    assert verdicts == [f"VERDICT: FAIL - card-sort {theme}" for theme in THEMES]


@pytest.mark.parametrize("page", [{"breaks": 0}, {"disables": 0}, {"breaks": 5}],
                         ids=["next-card-does-nothing", "next-card-disabled", "stops-at-card-6"])
def test_card_sort_render_fails_when_stepping_through_the_deck_breaks(devtools, page):
    # "Next card" that stops working leaves the check on the cards it reached: it must fail, not
    # pass on what it measured there.
    measured = _card_sort_measure(**page)
    assert measured["cardsChecked"] < measured["deckSize"] == 12, measured
    proc, verdicts = _card_sort_verdicts(devtools, measured)
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    assert verdicts == [f"VERDICT: FAIL - card-sort {theme}" for theme in THEMES]


def test_card_sort_render_fails_when_one_cards_miss_feedback_overflows(devtools):
    # The "Missed" feedback is the longest text a card shows. On card 7 it overflows the card;
    # its "Right" feedback fits.
    measured = _card_sort_measure(miss_on=6)
    assert measured["worstDelta"] == 12 and measured["cardScrolls"] is True, measured
    proc, verdicts = _card_sort_verdicts(devtools, measured)
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    assert verdicts == [f"VERDICT: FAIL - card-sort {theme}" for theme in THEMES]


@pytest.mark.parametrize("defect", [
    {"cardsChecked": 1},
    {"cardsChecked": 11},
    {"missesChecked": 11},
    {"deckSize": 0, "cardsChecked": 0, "missesChecked": 0},
    {"deckSize": None},
    {"cardsChecked": None},
    {"missesChecked": None},
], ids=["one-card", "eleven-cards", "a-miss-unseen", "empty-deck", "no-deck-size",
        "no-card-count", "no-miss-count"])
def test_card_sort_verdict_requires_the_whole_deck_and_every_miss(devtools, defect):
    pages = _card_sort_pages(sort_defect={k: v for k, v in defect.items() if v is not None})
    for key in [k for k, v in defect.items() if v is None]:
        pages['measureCardSort("red-night")'].pop(key)
    proc = run(render_tool("card_sort"), "http://127.0.0.1:9", port=devtools(pages))
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    assert _verdicts(proc)[-2:] == [
        "VERDICT: FAIL - card-sort red-night",
        "VERDICT: PASS - law red-night",
    ]


# --- C69: a fit run measures a predict stage with each chip chosen, too ---------------------------


# A predict stage as far as render_fit's MEASURE sees it: three chips, a Lock it in button whose
# bottom sits at 477 px, or at 481 px while chip `OVERFLOW_WITH` is chosen.
PREDICT_PAGE = """
const OVERFLOW_WITH = {overflow_with};
let chosen = null;
const rect = (left, top, right, bottom) => ({{
  left, top, right, bottom, width: right - left, height: bottom - top,
}});
const plain = props => Object.assign({{
  parentElement: null, scrollWidth: 0, clientWidth: 0, scrollHeight: 0, clientHeight: 0,
  clientLeft: 0, clientTop: 0, textContent: "", getClientRects: () => [1],
  getAttribute: () => null, matches: () => false,
}}, props);
const commit = plain({{
  textContent: "Lock it in", matches: sel => sel === ".btn--primary",
  getBoundingClientRect: () => rect(560, 404, 800,
                                    OVERFLOW_WITH !== null && chosen === OVERFLOW_WITH ? 481 : 477),
}});
const chips = ["A", "B", "C"].map((key, i) => {{
  const label = plain({{ textContent: key + " Choice " + key,
                         getBoundingClientRect: () => rect(i * 260, 310, i * 260 + 250, 400) }});
  return Object.assign(label, {{
    key, querySelector: sel => (sel === ".predict-chip__key" ? {{ textContent: key }} : null),
  }});
}});
const radios = chips.map(chip => ({{
  checked: false, disabled: false,
  closest: sel => (sel === ".predict-chip" ? chip : null),
  dispatchEvent(event) {{
    if (event.type !== "change" || !event.bubbles) throw new Error("not a bubbling change");
    const on = radios.find(radio => radio.checked);
    chosen = on ? on.chip.key : null;
    return true;
  }},
  chip,
}}));
const panel = plain({{
  hidden: false,
  querySelectorAll(sel) {{
    if (sel === "button") return [commit];
    if (sel.includes(".predict-chip")) return chips;
    if (sel.includes('input[type="radio"]')) return radios;
    return [];
  }},
}});
globalThis.window = {{ innerWidth: 800, innerHeight: 480 }};
globalThis.getComputedStyle = () => ({{
  visibility: "visible", overflowX: "visible", overflowY: "visible",
}});
globalThis.document = {{
  querySelectorAll: sel => (sel === ".stage-panel" ? [panel] : []),
  querySelector: sel => (sel.includes('data-stage="predict"') ? panel : null),
}};
const result = {measure};
if (chosen !== null || radios.some(radio => radio.checked)) throw new Error("chips left chosen");
console.log(JSON.stringify(result));
"""


def _predict_measure(overflow_with=None):
    harness = PREDICT_PAGE.format(
        overflow_with="null" if overflow_with is None else json.dumps(overflow_with),
        measure=_page_snippet(render_tool("fit"), "MEASURE") % "predict")
    return _run_page_snippet(harness)


def test_render_fit_measures_the_predict_stage_with_each_chip_chosen(devtools, tmp_path):
    measured = _predict_measure()
    names = [control["name"] for control in measured["controls"]]
    for key in "ABC":
        assert f"Lock it in with {key} chosen" in names, names
    port = devtools({PREDICT_FIT: measured})
    proc = run(render_tool("fit"), "http://127.0.0.1:1/lesson/39", str(tmp_path / "predict.png"),
               "predict", port=port)
    assert_ends(proc, 0, "VERDICT: PASS")


def test_render_fit_fails_when_a_chosen_chip_pushes_the_commit_off_the_screen(devtools, tmp_path):
    # Choosing a chip swaps in the longer status line. If that pushes Lock it in past 480 px the
    # run must fail, though the stage fits before a choice.
    measured = _predict_measure(overflow_with="B")
    port = devtools({PREDICT_FIT: measured})
    proc = run(render_tool("fit"), "http://127.0.0.1:1/lesson/39", str(tmp_path / "predict.png"),
               "predict", port=port)
    assert_ends(proc, 1, "VERDICT: FAIL - predict: Lock it in with B chosen is outside 800x480 "
                         "(560, 404, 800, 481)")
    assert "predict Commit bottom = 481px" in proc.stdout


SURVEY_FITS = {
    "doc": [800, 480],
    "back": True,
    "badge": "CACHED",
    "rows": 11,
    "listScrolls": True,
    "noRowOverflow": True,
    "controlsFit": True,
    "explainScrolls": True,
    "completeVisible": True,
}


def _survey_pages(*, defect=None):
    pages = {}
    for theme in THEMES:
        row = {**SURVEY_FITS, "theme": theme}
        if theme == "red-night":
            row.update(defect or {})
        pages[f"measureSurvey({json.dumps(theme)})"] = row
    return pages


def test_survey_render_checks_populated_panel_in_all_three_themes(devtools):
    port = devtools(_survey_pages())
    proc = run(render_tool("survey"), "http://127.0.0.1:9", port=port)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert _verdicts(proc) == [
        "VERDICT: PASS - survey dark",
        "VERDICT: PASS - survey sunlight",
        "VERDICT: PASS - survey red-night",
    ]


@pytest.mark.parametrize("defect", [
    {"back": False},
    {"doc": [801, 480]},
    {"doc": [800, 481]},
    {"badge": "LIVE"},
    {"badge": "CACHED · 45s"},
    {"badge": "NO RADIO"},
    {"rows": 0},
    {"listScrolls": False},
    {"noRowOverflow": False},
    {"controlsFit": False},
    {"explainScrolls": False},
    {"completeVisible": False},
    {"theme": "dark"},
])
def test_survey_render_fails_when_populated_panel_overflows_or_stays_empty(devtools, defect):
    port = devtools(_survey_pages(defect=defect))
    proc = run(render_tool("survey"), "http://127.0.0.1:9", port=port)
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    assert _verdicts(proc)[-1] == "VERDICT: FAIL - survey red-night"


def test_survey_render_never_posts_predict_to_console_and_stubs_fetch():
    # F1: render_survey.py must never POST /api/predict into the console it runs against.
    # First prove the script blocks /api/predict at the network layer and never calls
    # fetch('/api/predict') even when L39's observe stage lacks the census on the target console.
    import re

    seen_evals = []
    observe_probes = []
    blocked_urls = []

    class RecordingDevTools(FakeDevTools):
        def _result(self, msg):
            method = msg.get("method")
            if method == "Network.setBlockedURLs":
                blocked_urls.extend(msg.get("params", {}).get("urls", []))
            if method == "Runtime.evaluate":
                expr = msg.get("params", {}).get("expression", "")
                seen_evals.append(expr)
                if ('data-stage="observe"' in expr and "measureSurvey" not in expr
                        and "document.write(" not in expr):
                    observe_probes.append(expr)
                    return {"result": {"type": "boolean", "value": False}}
            return super()._result(msg)

    fake = RecordingDevTools(_survey_pages())
    try:
        proc = run(render_tool("survey"), "http://127.0.0.1:9", port=fake.port)
    finally:
        fake.close()
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert observe_probes, "render_survey.py did not probe the observe stage for a census"
    assert any(expr.startswith("document.open(); document.write(") for expr in seen_evals)
    # The shared block (render_scroll.block_console_api) covers /api/predict with the whole API.
    assert "*/api/*" in blocked_urls, blocked_urls
    assert not any(
        re.search(r"\bfetch\s*\(\s*['\"][^'\"]*/api/predict", expr) for expr in seen_evals
    ), f"render_survey.py posted /api/predict into the console: {seen_evals!r}"

    # Second, run the actual fetch_shim under node and prove both /api/predict POSTs and
    # /api/survey GETs are stubbed without ever reaching origFetch.
    node = shutil.which("node")
    assert node, "node is required to test the SURVEY fetch shim"
    sys.path.insert(0, str(render_tool("survey").parent))
    try:
        import render_survey  # noqa: PLC0415
        shim = render_survey.fetch_shim(render_survey.populated_payload())
    finally:
        sys.path.remove(str(render_tool("survey").parent))
    harness = f"""
const assert = require("node:assert/strict");
let origCalls = 0;
function FakeResponse(body, init) {{
  this.status = (init && init.status) || 200;
  this.ok = this.status >= 200 && this.status < 300;
  this._body = body;
  this.json = () => Promise.resolve(JSON.parse(body));
}}
globalThis.Response = FakeResponse;
const origFetch = () => {{ origCalls += 1; return Promise.resolve(new FakeResponse("{{}}")); }};
globalThis.window = {{ fetch: origFetch }};
{shim}
(async () => {{
  const pred = await window.fetch("/api/predict?lesson_id=39", {{
    method: "POST",
    body: "prediction=envelope-only",
  }});
  assert.equal(pred.status, 200);
  const survey = await window.fetch("/api/survey");
  const data = await survey.json();
  assert.equal(data.available, true);
  assert.equal(data.cached, true);
  assert.equal("age_s" in data, false);
  assert.equal(origCalls, 0, "fetch_shim let a write or survey request reach the console");
}})().catch(err => {{ console.error(err); process.exit(1); }});
"""
    node_proc = subprocess.run([node, "-e", harness], capture_output=True, text=True, timeout=15)
    assert node_proc.returncode == 0, node_proc.stdout + node_proc.stderr


def test_survey_render_selects_observe_and_not_operate():
    source = render_tool("survey").read_text(encoding="utf-8").replace(r'\"', '"')
    assert '.stage-panel[data-stage="observe"]' in source
    assert 'data-stage="operate"' not in source


LIVE_FIND_SCREEN_FITS = {
    "doc": [800, 480],
    "back": True,
    "controlsFit": True,
    "keyHeights": [76, 74, 74, 74],
    "promptFontPx": 20,
    "evidenceFontPx": 18,
    "distinctMarks": True,
}
LIVE_FIND_TILE_FITS = {
    "doc": [800, 480],
    "overflowY": "auto",
    "tilesWithClippedMeta": 0,
    "distinctMarks": True,
}
LIVE_FIND_RACK_FITS = {
    "doc": [800, 480],
    "back": True,
    "backHref": "/unit/4/challenge",
    "backLabel": "Live find",
    "titleUnclipped": True,
}


def _live_find_pages(*, screen_defect=None, tile_defect=None, rack_defect=None):
    pages = {}
    for theme in THEMES:
        for unit in (4, 5):
            tile = {**LIVE_FIND_TILE_FITS, "theme": theme}
            screen = {**LIVE_FIND_SCREEN_FITS, "theme": theme}
            if unit == 5:
                screen["keyHeights"] = [76, 74, 74, 74, 74, 74, 74]
            if theme == "red-night" and unit == 5:
                tile.update(tile_defect or {})
                screen.update(screen_defect or {})
            pages[f"measureFindTile({json.dumps(theme)}, {unit})"] = tile
            pages[f"measureFindScreen({json.dumps(theme)}, {unit})"] = screen
        rack = {**LIVE_FIND_RACK_FITS, "theme": theme}
        if theme == "red-night":
            rack.update(rack_defect or {})
        pages[f"measureFindRack({json.dumps(theme)})"] = rack
    return pages


def test_live_find_render_checks_tiles_screens_and_rack_in_all_three_themes(devtools):
    port = devtools(_live_find_pages())
    proc = run(render_tool("live_find"), "http://127.0.0.1:9", port=port)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert _verdicts(proc) == [
        "VERDICT: PASS - live-find tile u4 dark",
        "VERDICT: PASS - live-find screen u4 dark",
        "VERDICT: PASS - live-find tile u5 dark",
        "VERDICT: PASS - live-find screen u5 dark",
        "VERDICT: PASS - live-find rack dark",
        "VERDICT: PASS - live-find tile u4 sunlight",
        "VERDICT: PASS - live-find screen u4 sunlight",
        "VERDICT: PASS - live-find tile u5 sunlight",
        "VERDICT: PASS - live-find screen u5 sunlight",
        "VERDICT: PASS - live-find rack sunlight",
        "VERDICT: PASS - live-find tile u4 red-night",
        "VERDICT: PASS - live-find screen u4 red-night",
        "VERDICT: PASS - live-find tile u5 red-night",
        "VERDICT: PASS - live-find screen u5 red-night",
        "VERDICT: PASS - live-find rack red-night",
    ]


def test_live_find_render_accepts_keys_at_touch_floor(devtools):
    port = devtools(_live_find_pages(screen_defect={"keyHeights": [64] * 7}))
    proc = run(render_tool("live_find"), TEST_CONSOLE, port=port)
    assert "VERDICT: PASS - live-find screen u5 red-night" in _verdicts(proc), proc.stdout
    assert proc.returncode == 0, (proc.stdout, proc.stderr)


@pytest.mark.parametrize("kind, defect", [
    ("screen", {"doc": [800, 481]}),
    ("screen", {"back": False}),
    ("screen", {"controlsFit": False}),
    pytest.param("screen", {"keyHeights": [76, 63, 74, 74, 74, 74, 74]},
                 id="key-below-touch-floor"),
    ("screen", {"keyHeights": [82, 74, 74, 74, 74, 74, 74]}),
    ("screen", {"promptFontPx": 17}),
    ("screen", {"evidenceFontPx": 16}),
    ("screen", {"distinctMarks": False}),
    ("tile", {"tilesWithClippedMeta": 1}),
    ("tile", {"distinctMarks": False}),
    ("rack", {"back": False}),
    ("rack", {"titleUnclipped": False}),
])
def test_live_find_render_fails_on_overflow_undersized_key_or_matching_marks(
    devtools, kind, defect
):
    kwargs = {f"{kind}_defect": defect}
    port = devtools(_live_find_pages(**kwargs))
    proc = run(render_tool("live_find"), "http://127.0.0.1:9", port=port)
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    expected = {
        "screen": "VERDICT: FAIL - live-find screen u5 red-night",
        "tile": "VERDICT: FAIL - live-find tile u5 red-night",
        "rack": "VERDICT: FAIL - live-find rack red-night",
    }[kind]
    assert expected in _verdicts(proc)


def test_recall_render_console_uses_no_radio_probe(tmp_path, monkeypatch):
    # F5: render_recall.py must pass a no-radio probe so it never touches a live SDR bus.
    sys.path.insert(0, str(render_tool("recall").parent))
    try:
        import render_recall  # noqa: PLC0415
    finally:
        sys.path.remove(str(render_tool("recall").parent))

    captured: dict = {}

    def fake_create_app(*args, **kwargs):
        captured["kwargs"] = kwargs
        return object()

    class FakeServer:
        def __init__(self, _config):
            self.should_exit = False

        def run(self):
            return None

    class FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

    monkeypatch.setattr(render_recall, "create_app", fake_create_app)
    monkeypatch.setattr(render_recall.uvicorn, "Server", FakeServer)
    monkeypatch.setattr(render_recall, "urlopen", lambda *_a, **_kw: FakeResp())

    server, thread, _base = render_recall._run_server(tmp_path, lambda: 1_700_000_000.0)
    render_recall._stop_server(server, thread)

    probe_fn = captured["kwargs"].get("probe")
    assert callable(probe_fn), "render_recall._run_server must pass a no-radio probe"
    probe = probe_fn()
    assert probe.present is False


RACK_FIELD_FITS = {
    "doc": [800, 480],
    "visible": True,
    "titleUnclipped": True,
}
FIELD_PAGE_FITS = {
    "doc": [800, 480],
    "back": True,
    "scrolls": True,
    "lastVisible": True,
    "noOverflow": True,
    "noSplitHyphens": True,
    "bodyPx": 18,
    "codePx": 18,
}


def _field_pages(*, page_defect=None, rack_defect=None):
    pages = {}
    target = _rack_status_target()
    for theme in THEMES:
        rack = {**RACK_FIELD_FITS, "theme": theme, "target": target}
        page = {**FIELD_PAGE_FITS, "theme": theme}
        if theme == "red-night":
            rack.update(rack_defect or {})
            page.update(page_defect or {})
        pages[f"measureRackField({json.dumps(theme)})"] = rack
        pages[f"measureFieldPage({json.dumps(theme)},"] = page
    return pages


def test_field_render_checks_rack_and_page_including_no_split_hyphens(devtools):
    port = devtools(_field_pages())
    proc = run(render_tool("field"), "http://127.0.0.1:9", port=port)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert _verdicts(proc) == [
        "VERDICT: PASS - rack-field-ism dark",
        "VERDICT: PASS - rack-field-waterfall dark",
        "VERDICT: PASS - field dark",
        "VERDICT: PASS - rack-field-ism sunlight",
        "VERDICT: PASS - rack-field-waterfall sunlight",
        "VERDICT: PASS - field sunlight",
        "VERDICT: PASS - rack-field-ism red-night",
        "VERDICT: PASS - rack-field-waterfall red-night",
        "VERDICT: PASS - field red-night",
    ]


def test_field_render_accepts_field_key_at_status_bar_floor(devtools):
    port = devtools(_field_pages(rack_defect={"target": [64, 53]}))
    proc = run(render_tool("field"), TEST_CONSOLE, port=port)
    for rack in ("ism", "waterfall"):
        assert f"VERDICT: PASS - rack-field-{rack} red-night" in _verdicts(proc), proc.stdout
    assert proc.returncode == 0, (proc.stdout, proc.stderr)


@pytest.mark.parametrize("defect", [
    {"noSplitHyphens": False},
    {"noOverflow": False},
    {"bodyPx": 17},
    {"codePx": 17},
])
def test_field_render_fails_on_split_hyphen_overflow_or_small_font(devtools, defect):
    port = devtools(_field_pages(page_defect=defect))
    proc = run(render_tool("field"), "http://127.0.0.1:9", port=port)
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    assert _verdicts(proc)[-1] == "VERDICT: FAIL - field red-night"


BANDMAP_HOME_FITS = {
    "doc": [800, 480],
    "bandsKey": [76, 72],
    "bandsInViewport": True,
    "titleUnclipped": True,
    "exitWhole": True,
}
BANDMAP_PAGE_FITS = {
    "doc": [800, 480],
    "back": True,
    "captionSingleLine": True,
    "captionUnclipped": True,
    "keyVisible": True,
    "headingsForcedUpper": False,
    "overviewBounds": [18, 782],
    "entriesClientH": 308,
    "rowCount": 24,
    "minRowH": 76,
    "rowsOverlap": False,
    "clippedLines": 0,
    "replayRadius": "0px",
    "replayText": "REPLAY ONLY",
    "lessonBordersDouble": True,
    "offDialBordersDashed": True,
    "minFontPx": 18,
}
BANDMAP_END_FITS = {
    "scrollTop": 1800,
    "lastOffDialVisible": True,
    "noRadioVisible": True,
}


def _bandmap_pages(*, home_defect=None, page_defect=None, end_defect=None):
    pages = {}
    for theme in THEMES:
        home = {**BANDMAP_HOME_FITS, "theme": theme}
        page = {**BANDMAP_PAGE_FITS, "theme": theme}
        end = {**BANDMAP_END_FITS, "theme": theme}
        if theme == "red-night":
            home.update(home_defect or {})
            page.update(page_defect or {})
            end.update(end_defect or {})
        pages[f"measureBandmapHome({json.dumps(theme)})"] = home
        pages[f"measureBandmapPage({json.dumps(theme)})"] = page
        pages[f"measureBandmapEnd({json.dumps(theme)})"] = end
    return pages


def test_bandmap_render_checks_home_and_bands_in_all_three_themes(devtools):
    port = devtools(_bandmap_pages())
    proc = run(render_tool("bandmap"), "http://127.0.0.1:9", port=port)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert _verdicts(proc) == [
        "VERDICT: PASS - bandmap home dark",
        "VERDICT: PASS - bandmap dark",
        "VERDICT: PASS - bandmap home sunlight",
        "VERDICT: PASS - bandmap sunlight",
        "VERDICT: PASS - bandmap home red-night",
        "VERDICT: PASS - bandmap red-night",
    ]


@pytest.mark.parametrize("fits, label", [
    pytest.param({"home_defect": {"bandsKey": [64, 53]}}, "bandmap home", id="bands-key"),
    pytest.param({"page_defect": {"minRowH": 64}}, "bandmap", id="band-rows"),
])
def test_bandmap_render_accepts_keys_at_their_floors(devtools, fits, label):
    port = devtools(_bandmap_pages(**fits))
    proc = run(render_tool("bandmap"), TEST_CONSOLE, port=port)
    assert f"VERDICT: PASS - {label} red-night" in _verdicts(proc), proc.stdout
    assert proc.returncode == 0, (proc.stdout, proc.stderr)


@pytest.mark.parametrize("kind, defect", [
    ("home", {"doc": [800, 481]}),
    pytest.param("home", {"bandsKey": [63, 75]}, id="bands-key-below-width-floor"),
    pytest.param("home", {"bandsKey": [76, 52]}, id="bands-key-below-bar-height-floor"),
    ("home", {"bandsInViewport": False}),
    ("home", {"titleUnclipped": False}),
    ("home", {"exitWhole": False}),
    ("page", {"doc": [801, 480]}),
    ("page", {"back": False}),
    ("page", {"captionSingleLine": False}),
    ("page", {"captionUnclipped": False}),
    ("page", {"keyVisible": False}),
    ("page", {"headingsForcedUpper": True}),
    ("page", {"overviewBounds": [17, 782]}),
    ("page", {"overviewBounds": [18, 783]}),
    ("page", {"entriesClientH": 279}),
    pytest.param("page", {"minRowH": 63}, id="row-below-touch-floor"),
    ("page", {"rowsOverlap": True}),
    ("page", {"clippedLines": 1}),
    ("page", {"replayRadius": "16px"}),
    ("page", {"replayText": "REPLAY"}),
    ("page", {"lessonBordersDouble": False}),
    ("page", {"offDialBordersDashed": False}),
    ("page", {"minFontPx": 16}),
    ("end", {"lastOffDialVisible": False}),
    ("end", {"noRadioVisible": False}),
])
def test_bandmap_render_fails_on_layout_or_shape_defects(devtools, kind, defect):
    kwargs = {f"{kind}_defect": defect}
    port = devtools(_bandmap_pages(**kwargs))
    proc = run(render_tool("bandmap"), "http://127.0.0.1:9", port=port)
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    expected = (
        "VERDICT: FAIL - bandmap home red-night"
        if kind == "home"
        else "VERDICT: FAIL - bandmap red-night"
    )
    assert expected in _verdicts(proc)


CLOSING_PREDICT_FITS = {
    "doc": [800, 480],
    "back": True,
    "chipsFit": True,
    "commitFit": True,
    "commitBottom": 477,
}
CLOSING_UNSEALED_FITS = {
    "doc": [800, 480],
    "back": True,
    "codePx": 18,
    "noOverflow": True,
    "cmdVisibleAtTop": True,
    "noSplitHyphens": True,
    "operateFoot": True,
    "observeFoot": True,
    "explainFoot": True,
    "completeVisible": True,
}


def _closing_pages(*, predict_defect=None, stages_defect=None):
    pages = {}
    for theme in THEMES:
        pred = {**CLOSING_PREDICT_FITS, "theme": theme}
        stages = {**CLOSING_UNSEALED_FITS, "theme": theme}
        if theme == "red-night":
            pred.update(predict_defect or {})
            stages.update(stages_defect or {})
        pages[f"measureClosingPredict({json.dumps(theme)})"] = pred
        pages[f"measureClosingUnsealed({json.dumps(theme)},"] = stages
    return pages


def test_closing_render_checks_all_stages_in_all_three_themes(devtools):
    port = devtools(_closing_pages())
    proc = run(render_tool("closing"), "http://127.0.0.1:9", port=port)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert _verdicts(proc) == [
        "VERDICT: PASS - closing-predict dark",
        "VERDICT: PASS - closing-stages dark",
        "VERDICT: PASS - closing-predict sunlight",
        "VERDICT: PASS - closing-stages sunlight",
        "VERDICT: PASS - closing-predict red-night",
        "VERDICT: PASS - closing-stages red-night",
    ]


@pytest.mark.parametrize("kind, defect", [
    ("predict", {"chipsFit": False}),
    ("predict", {"commitFit": False}),
    ("stages", {"cmdVisibleAtTop": False}),
    ("stages", {"noSplitHyphens": False}),
    ("stages", {"noOverflow": False}),
    ("stages", {"codePx": 17}),
    ("stages", {"completeVisible": False}),
])
def test_closing_render_fails_on_overflow_split_hyphen_or_missing_complete(devtools, kind, defect):
    kwargs = {f"{kind}_defect": defect}
    port = devtools(_closing_pages(**kwargs))
    proc = run(render_tool("closing"), "http://127.0.0.1:9", port=port)
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    expected = (
        "VERDICT: FAIL - closing-predict red-night"
        if kind == "predict"
        else "VERDICT: FAIL - closing-stages red-night"
    )
    assert expected in _verdicts(proc)


SOLO_TILE_FITS = {
    "doc": [800, 480],
    "overflowY": "auto",
    "tilesWithClippedMeta": 0,
    "distinctMarks": True,
}
SOLO_SCREEN_FITS = {
    "doc": [800, 480],
    "back": True,
    "huntFits": True,
    "huntKeyHeights": [76, 74],
    "stepAFits": True,
    "stepAHeights": [76, 76, 76],
    "stepBFits": True,
    "footSameRow": True,
    "stepBChipHeights": [76, 76, 76],
    "stepBFootHeights": [74, 74],
    "stepBBottom": 472,
    "resultFits": True,
    "resultHeights": [74, 74],
    "distinctResultParts": True,
    "promptGlow": False,
    "minFontPx": 18,
}
SOLO_HOME_FITS = {
    "doc": [800, 480],
    "overflowY": "auto",
    "tilesWithClippedMeta": 0,
    "distinctMarks": True,
    "capstoneHref": "/capstone",
    "trackTilesLastReachable": True,
    "firstThreeRowsWhole": True,
}
SOLO_RACK_FITS = {
    "doc": [800, 480],
    "back": True,
    "backHref": "/unit/4/solo",
    "backLabel": "Solo",
    "rdsPickHref": "/operate/rds?back=/unit/4/solo",
    "titleUnclipped": True,
}
CAPSTONE_RACK_FITS = {
    "doc": [800, 480],
    "back": True,
    "backHref": "/capstone",
    "backLabel": "Capstone",
    "rdsPickHref": "/operate/rds?back=/capstone",
    "titleUnclipped": True,
}


def _solo_pages(
    *,
    tile_defect=None,
    screen_defect=None,
    home_defect=None,
    capstone_defect=None,
    rack_defect=None,
    capstone_rack_defect=None,
):
    pages = {}
    for theme in THEMES:
        tile = {**SOLO_TILE_FITS, "theme": theme}
        screen = {**SOLO_SCREEN_FITS, "theme": theme}
        home = {**SOLO_HOME_FITS, "theme": theme}
        capstone = {**SOLO_SCREEN_FITS, "theme": theme, "huntNotesFit": True,
                    "huntCluePx": 20, "huntBottom": 471, "resultReadingFits": True,
                    "resultLegsMatch": True, "resultSummaryFits": True, "resultScrollWorks": True}
        rack = {**SOLO_RACK_FITS, "theme": theme}
        cap_rack = {**CAPSTONE_RACK_FITS, "theme": theme}
        if theme == "red-night":
            tile.update(tile_defect or {})
            screen.update(screen_defect or {})
            home.update(home_defect or {})
            capstone.update(capstone_defect or {})
            rack.update(rack_defect or {})
            cap_rack.update(capstone_rack_defect or {})
        pages[f"measureSoloTile({json.dumps(theme)})"] = tile
        pages[f"measureSoloScreen({json.dumps(theme)},"] = screen
        pages[f"measureSoloHome({json.dumps(theme)})"] = home
        pages[f"measureCapstoneScreen({json.dumps(theme)},"] = capstone
        pages[f"measureSoloRack({json.dumps(theme)})"] = rack
        pages[f"measureCapstoneRack({json.dumps(theme)})"] = cap_rack
    return pages


def test_solo_render_checks_tile_views_and_rack_in_all_three_themes(devtools):
    port = devtools(_solo_pages())
    proc = run(render_tool("solo"), "http://127.0.0.1:9", port=port, fast=False)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert _verdicts(proc) == [
        "VERDICT: PASS - solo tile u4 dark",
        "VERDICT: PASS - solo screen u4 dark",
        "VERDICT: PASS - solo tile u5 dark",
        "VERDICT: PASS - solo screen u5 dark",
        "VERDICT: PASS - solo tile u8 dark",
        "VERDICT: PASS - solo screen u8 dark",
        "VERDICT: PASS - solo tile u9 dark",
        "VERDICT: PASS - solo screen u9 dark",
        "VERDICT: PASS - solo home capstone dark",
        "VERDICT: PASS - solo capstone leg0 dark",
        "VERDICT: PASS - solo capstone leg1 dark",
        "VERDICT: PASS - solo capstone leg2 dark",
        "VERDICT: PASS - solo rack dark",
        "VERDICT: PASS - solo capstone rack dark",
        "VERDICT: PASS - solo tile u4 sunlight",
        "VERDICT: PASS - solo screen u4 sunlight",
        "VERDICT: PASS - solo tile u5 sunlight",
        "VERDICT: PASS - solo screen u5 sunlight",
        "VERDICT: PASS - solo tile u8 sunlight",
        "VERDICT: PASS - solo screen u8 sunlight",
        "VERDICT: PASS - solo tile u9 sunlight",
        "VERDICT: PASS - solo screen u9 sunlight",
        "VERDICT: PASS - solo home capstone sunlight",
        "VERDICT: PASS - solo capstone leg0 sunlight",
        "VERDICT: PASS - solo capstone leg1 sunlight",
        "VERDICT: PASS - solo capstone leg2 sunlight",
        "VERDICT: PASS - solo rack sunlight",
        "VERDICT: PASS - solo capstone rack sunlight",
        "VERDICT: PASS - solo tile u4 red-night",
        "VERDICT: PASS - solo screen u4 red-night",
        "VERDICT: PASS - solo tile u5 red-night",
        "VERDICT: PASS - solo screen u5 red-night",
        "VERDICT: PASS - solo tile u8 red-night",
        "VERDICT: PASS - solo screen u8 red-night",
        "VERDICT: PASS - solo tile u9 red-night",
        "VERDICT: PASS - solo screen u9 red-night",
        "VERDICT: PASS - solo home capstone red-night",
        "VERDICT: PASS - solo capstone leg0 red-night",
        "VERDICT: PASS - solo capstone leg1 red-night",
        "VERDICT: PASS - solo capstone leg2 red-night",
        "VERDICT: PASS - solo rack red-night",
        "VERDICT: PASS - solo capstone rack red-night",
    ]


def test_solo_render_accepts_screen_keys_at_touch_floor(devtools):
    floors = {key: [64] * len(SOLO_SCREEN_FITS[key]) for key in (
        "huntKeyHeights", "stepAHeights", "stepBChipHeights", "stepBFootHeights", "resultHeights",
    )}
    port = devtools(_solo_pages(screen_defect=floors, capstone_defect=floors))
    proc = run(render_tool("solo"), TEST_CONSOLE, port=port, fast=False)
    assert "VERDICT: PASS - solo screen u4 red-night" in _verdicts(proc), proc.stdout
    assert "VERDICT: PASS - solo capstone leg0 red-night" in _verdicts(proc), proc.stdout
    assert proc.returncode == 0, (proc.stdout, proc.stderr)


@pytest.mark.parametrize("kind, defect", [
    ("tile", {"tilesWithClippedMeta": 1}),
    ("tile", {"distinctMarks": False}),
    ("screen", {"doc": [800, 481]}),
    ("screen", {"stepBFits": False}),
    ("screen", {"footSameRow": False}),
    pytest.param("screen", {"stepBFootHeights": [63, 74]}, id="step-b-footer-below-touch-floor"),
    ("screen", {"promptGlow": True}),
    ("screen", {"minFontPx": 17}),
    ("screen", {"distinctResultParts": False}),
    ("home", {"tilesWithClippedMeta": 1}),
    ("home", {"trackTilesLastReachable": False}),
    ("home", {"capstoneHref": "/wrong"}),
    ("capstone", {"huntFits": False}),
    pytest.param("capstone", {"huntNotesFit": False}, id="capstone-notes-clipped"),
    pytest.param("capstone", {"huntCluePx": 19}, id="capstone-clues-too-small"),
    pytest.param("capstone", {"huntBottom": 481}, id="capstone-hunt-bottom"),
    pytest.param("capstone", {"resultReadingFits": False}, id="capstone-reading-overflow"),
    pytest.param("capstone", {"resultLegsMatch": False}, id="capstone-result-incomplete"),
    pytest.param("capstone", {"resultSummaryFits": False}, id="capstone-summary-overflow"),
    pytest.param("capstone", {"resultScrollWorks": False}, id="capstone-scroll-conventions"),
    ("capstone", {"stepBFits": False}),
    ("capstone", {"promptGlow": True}),
    ("rack", {"backHref": "/"}),
    ("rack", {"rdsPickHref": "/operate/rds"}),
    ("capstone_rack", {"backHref": "/"}),
    ("capstone_rack", {"rdsPickHref": "/operate/rds"}),
])
def test_solo_render_fails_on_overflow_stepb_foot_glow_or_lost_back(devtools, kind, defect):
    kwargs = {f"{kind}_defect": defect}
    port = devtools(_solo_pages(**kwargs))
    proc = run(render_tool("solo"), "http://127.0.0.1:9", port=port, fast=False)
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    expected = {
        "tile": "VERDICT: FAIL - solo tile u4 red-night",
        "screen": "VERDICT: FAIL - solo screen u4 red-night",
        "home": "VERDICT: FAIL - solo home capstone red-night",
        "capstone": "VERDICT: FAIL - solo capstone leg0 red-night",
        "rack": "VERDICT: FAIL - solo rack red-night",
        "capstone_rack": "VERDICT: FAIL - solo capstone rack red-night",
    }[kind]
    assert expected in _verdicts(proc)
    # The defect is set in red-night only, so every other theme passes: the case fails on its key.
    elsewhere = [v for v in _verdicts(proc)
                 if v.startswith("VERDICT: FAIL") and not v.endswith(" red-night")]
    assert not elsewhere, f"a view failed outside the red-night defect: {elsewhere}"


def test_solo_home_render_fails_when_first_three_rows_overflow_at_load(devtools):
    port = devtools(_solo_pages(home_defect={"firstThreeRowsWhole": False}))
    proc = run(render_tool("solo"), "http://127.0.0.1:9", port=port, fast=False)
    verdicts = _verdicts(proc)
    home = [v for v in verdicts if " - solo home " in v]
    assert proc.returncode == 1, (
        f"firstThreeRowsWhole=False was not rejected: {home}", proc.stderr)
    assert [v for v in verdicts if v.startswith("VERDICT: FAIL")] == [
        "VERDICT: FAIL - solo home capstone red-night",
    ]
    for theme in ("dark", "sunlight"):
        assert f"VERDICT: PASS - solo home capstone {theme}" in verdicts


EXAM_SIM_CASES = [
    (qid, state, theme)
    for theme in THEMES
    for qid, states in (("T2C06", ("no-skips", "with-skips")),
                        ("T7B06", ("no-skips", "with-skips", "last-deferred")),
                        ("T1F07", ("no-skips", "with-skips")),
                        ("T2A06", ("no-skips", "with-skips")))
    for state in states
]
EXAM_SIM_FITS = {
    "doc": [800, 480], "viewport": [800, 480],
    "choicesFitInBody": True, "bodyBottom": 384, "cdBottom": 378,
    "headSingleRow": True, "footFits": True,
    "choiceKeysVisible": True, "choiceTextVisible": True,
    "bodyScrollTop": 0, "bodyScrollLeft": 0,
}


def _exam_sim_tool():
    path = render_tool("exam_sim")
    assert path.is_file(), "the scratch practice-exam render check has not been implemented"
    return path


def _exam_sim_verdicts(failing=None):
    return sorted(f"VERDICT: {'FAIL' if case == failing else 'PASS'} - exam sim {' '.join(case)}"
                  for case in EXAM_SIM_CASES)


def _exam_sim_pages(*, failing=None, defect=None):
    # Like the other theme fixtures, return the measurement only for the matching browser call.
    # The three leading args identify a seeded card on /exam/sim, not on the declared GET-walk page.
    def on_sim(measure):
        return lambda url: measure if urlsplit(url).path == "/exam/sim" else {}

    pages = {}
    for qid, state, theme in EXAM_SIM_CASES:
        measure = {**EXAM_SIM_FITS, "qid": qid, "state": state, "theme": theme, "path": "/exam/sim"}
        if (qid, state, theme) == failing:
            measure.update(defect)
        args = ", ".join(map(json.dumps, (qid, state, theme)))
        pages[f"measureExamSim({args}"] = on_sim(measure)
    return pages


def test_exam_sim_render_is_discovered_as_a_scratch_check():
    path = _exam_sim_tool()
    checks = {c.name: c for c in discover_checks(RENDER_DIR)}
    assert checks.get("exam_sim") == Check(path, "exam_sim", ("/exam",), True, 136)
    # GET /exam/sim can start a sim. The live render-page walk must stay read-only.
    assert "/exam" in RENDER_CHECK_PAGES and "/exam/sim" not in RENDER_CHECK_PAGES


def test_exam_sim_render_checks_exactly_the_27_seeded_cases(devtools):
    path = _exam_sim_tool()
    proc = run(path, port=devtools(_exam_sim_pages()), fast=False)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert sorted(_verdicts(proc)) == _exam_sim_verdicts()


@pytest.mark.parametrize("qid,state,defect", [
    pytest.param("T2C06", "no-skips", {"choicesFitInBody": False}, id="choices-fit"),
    pytest.param("T7B06", "with-skips", {"cdBottom": 511}, id="cd-below-body"),
    pytest.param("T1F07", "no-skips", {"headSingleRow": False}, id="wrapped-header"),
    pytest.param("T7B06", "last-deferred", {"footFits": False}, id="footer-clipped"),
    pytest.param("T2C06", "with-skips", {"doc": [800, 481]}, id="document-overflow"),
    pytest.param("T7B06", "last-deferred", {"choiceKeysVisible": False}, id="choice-key-hidden"),
    pytest.param("T2A06", "with-skips", {"choiceTextVisible": False}, id="choice-text-clipped"),
    pytest.param("T1F07", "with-skips", {"bodyScrollTop": 127}, id="reading-body-scrolled"),
])
def test_exam_sim_render_fails_only_the_red_night_case_with_a_defect(devtools, qid, state, defect):
    path = _exam_sim_tool()
    failing = (qid, state, "red-night")
    proc = run(path, port=devtools(_exam_sim_pages(failing=failing, defect=defect)), fast=False)
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    assert sorted(_verdicts(proc)) == _exam_sim_verdicts(failing)


def test_exam_sim_render_console_uses_no_radio_probe(tmp_path, monkeypatch):
    path = _exam_sim_tool()
    import runpy

    import sigint101.app

    class ProbeCaptured(Exception):
        pass

    def capture_probe(*_args, **kwargs):
        probe = kwargs.get("probe")
        assert callable(probe), "render_exam_sim._run_server must supply its own probe"
        assert probe().present is False
        raise ProbeCaptured  # No actual server is needed to inspect the app's hardware boundary.

    monkeypatch.setattr(sigint101.app, "create_app", capture_probe)
    monkeypatch.syspath_prepend(str(path.parent))
    exam_sim = runpy.run_path(str(path))
    with pytest.raises(ProbeCaptured):
        exam_sim["_run_server"](tmp_path)


def test_solo_render_console_uses_no_radio_probe(tmp_path, monkeypatch):
    sys.path.insert(0, str(render_tool("solo").parent))
    try:
        import render_solo  # noqa: PLC0415
    finally:
        sys.path.remove(str(render_tool("solo").parent))

    captured: dict = {}

    def fake_create_app(*args, **kwargs):
        captured["kwargs"] = kwargs
        return object()

    class FakeServer:
        def __init__(self, _config):
            self.should_exit = False

        def run(self):
            return None

    class FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

    monkeypatch.setattr(render_solo, "create_app", fake_create_app)
    monkeypatch.setattr(render_solo.uvicorn, "Server", FakeServer)
    monkeypatch.setattr(render_solo, "urlopen", lambda *_a, **_kw: FakeResp())

    server, thread, _base, _solo = render_solo._run_server(tmp_path, lambda: 1_764_330_000.0)
    render_solo._stop_server(server, thread)

    probe_fn = captured["kwargs"].get("probe")
    assert callable(probe_fn), "render_solo._run_server must pass a no-radio probe"
    assert probe_fn().present is False


def test_solo_render_fixture_uses_shipped_u4_solo_with_test_only_audit():
    from sigint101.solos import SOLO_AUDITS, SOLOS, solo_is_audited

    sys.path.insert(0, str(render_tool("solo").parent))
    try:
        import render_solo  # noqa: PLC0415
    finally:
        sys.path.remove(str(render_tool("solo").parent))

    solos, audits = render_solo._render_solo_fixture()
    shipped = next((s for s in SOLOS if s.id == "u4-solo"), None)
    assert shipped is not None
    assert shipped in solos
    assert solo_is_audited(shipped, audits) is True
    assert all(record not in SOLO_AUDITS.values() for record in audits.values())


def test_solo_render_fixture_includes_shipped_u5_solo_with_test_only_audit():
    from sigint101.solos import SOLO_AUDITS, SOLOS, solo_is_audited

    sys.path.insert(0, str(render_tool("solo").parent))
    try:
        import render_solo  # noqa: PLC0415
    finally:
        sys.path.remove(str(render_tool("solo").parent))

    solos, audits = render_solo._render_solo_fixture()
    shipped = next((s for s in SOLOS if s.id == "u5-solo"), None)
    assert shipped is not None
    assert shipped in solos
    assert solo_is_audited(shipped, audits) is True
    assert all(record not in SOLO_AUDITS.values() for record in audits.values())


def test_solo_render_fixture_includes_shipped_u8_solo_with_test_only_audit():
    from sigint101.solos import SOLO_AUDITS, SOLOS, solo_is_audited

    sys.path.insert(0, str(render_tool("solo").parent))
    try:
        import render_solo  # noqa: PLC0415
    finally:
        sys.path.remove(str(render_tool("solo").parent))

    solos, audits = render_solo._render_solo_fixture()
    shipped = next((s for s in SOLOS if s.id == "u8-solo"), None)
    assert shipped is not None
    assert shipped in solos
    assert solo_is_audited(shipped, audits) is True
    assert "/unit/8" in render_solo.RENDER_CHECK["pages"]
    assert "sstv" in render_solo._SAMPLE_EVIDENCE
    assert all(record not in SOLO_AUDITS.values() for record in audits.values())


def test_solo_render_fixture_includes_shipped_u9_solo_with_test_only_audit():
    from sigint101.solos import SOLO_AUDITS, SOLOS, solo_is_audited

    sys.path.insert(0, str(render_tool("solo").parent))
    try:
        import render_solo  # noqa: PLC0415
    finally:
        sys.path.remove(str(render_tool("solo").parent))

    solos, audits = render_solo._render_solo_fixture()
    shipped = next((s for s in SOLOS if s.id == "u9-solo"), None)
    assert shipped is not None
    assert shipped in solos
    assert solo_is_audited(shipped, audits) is True
    assert all(record not in SOLO_AUDITS.values() for record in audits.values())


def test_solo_render_fixture_includes_shipped_capstone_with_test_only_audit():
    from sigint101.solos import SOLO_AUDITS, SOLOS, solo_is_audited

    sys.path.insert(0, str(render_tool("solo").parent))
    try:
        import render_solo  # noqa: PLC0415
    finally:
        sys.path.remove(str(render_tool("solo").parent))

    solos, audits = render_solo._render_solo_fixture()
    shipped = next((s for s in SOLOS if s.id == "capstone-4-9"), None)
    assert shipped is not None
    assert shipped in solos
    assert solo_is_audited(shipped, audits) is True
    assert all(record not in SOLO_AUDITS.values() for record in audits.values())


def test_solo_capstone_render_uses_longest_feedback_with_a_mix_of_passes_and_misses():
    sys.path.insert(0, str(render_tool("solo").parent))
    try:
        import render_solo  # noqa: PLC0415
    finally:
        sys.path.remove(str(render_tool("solo").parent))

    solos, _audits = render_solo._render_solo_fixture()
    capstone = next(s for s in solos if s.unit_id is None)
    for index in range(len(capstone.legs)):
        payloads = render_solo._screen_payloads(capstone, index)
        for state in ("passed", "call_missed"):
            results = [leg.get("call_result") for leg in payloads[state]["legs"]]
            assert all(results), f"{state} must render all three calls"
            assert [result["legal_passed"] for result in results] == [
                state == "passed" or i == index for i in range(len(capstone.legs))
            ]
            assert [len(result["feedback"]) for result in results] == [
                max(len(option.feedback) for option in leg.why_options) for leg in capstone.legs
            ]


def test_capture_check_is_discovered_and_covers_the_capture_screen():
    check, = [check for check in CHECKS if check.name == "capture"]
    assert check.pages == ("/capture", "/operate/waterfall")
    assert "/capture" in RENDER_CHECK_PAGES


POWER_NOTICE_OK = {
    "doc": [800, 480],
    "roleAlert": True,
    "initialHidden": True,
    "countdownOk": True,
    "failedOk": True,
    "hiddenAfterClear": True,
    "aboveFigure": True,
    "countdownH": 68,
    "failedH": 88,
    "noticeTop": 75,
    "backBottom": 75,
    "headlinePx": 20,
    "detailPx": 18,
}


def _power_notice_pages(*, defect=None):
    pages = {}
    for theme in THEMES:
        def _answer(url, t=theme):
            m = {**POWER_NOTICE_OK, "theme": t}
            if t == "red-night" and url.endswith("/exam/review/T6C02") and defect:
                m.update(defect)
            return m
        pages[f"measurePowerNotice({json.dumps(theme)},"] = _answer
    return pages


def test_power_notice_render_checks_all_four_screens_in_all_three_themes(devtools):
    port = devtools(_power_notice_pages())
    proc = run(render_tool("power_notice"), "http://127.0.0.1:9", port=port)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    expected = [
        f"VERDICT: PASS - power-notice {name} {theme}"
        for theme in THEMES
        for name in ("home", "lesson1", "predict29", "figure")
    ]
    assert _verdicts(proc) == expected


@pytest.mark.parametrize("defect", [
    {"countdownOk": False},
    {"failedOk": False},
    {"hiddenAfterClear": False},
    {"aboveFigure": False},
    {"initialHidden": False},
    {"roleAlert": False},
])
def test_power_notice_render_fails_on_banner_or_zindex_defects(devtools, defect):
    port = devtools(_power_notice_pages(defect=defect))
    proc = run(render_tool("power_notice"), "http://127.0.0.1:9", port=port)
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    assert "VERDICT: FAIL - power-notice figure red-night" in _verdicts(proc)


METEOR_FITS = {
    "doc": [800, 480],
    "back": True,
    "minBackH": 75,
    "listen": True,
    "minListenH": 72,
    "listenOutsideGallery": True,
    "noHorizOverflow": True,
    "unclippedText": True,
    "maxPhaseLen": 42,
    "maxNoteLen": 73,
    "minFontPx": 18,
    "imageLoaded": True,
    "detailsVisible": True,
    "redNightFiltered": True,
    "statesChecked": 8,
}


def _meteor_pages(*, defect=None):
    pages = {}
    for theme in THEMES:
        row = {**METEOR_FITS, "theme": theme}
        if theme == "red-night" and defect:
            row.update(defect)
        pages[f"measureMeteor({json.dumps(theme)},"] = row
    return pages


def test_meteor_render_checks_all_states_in_all_three_themes(devtools):
    port = devtools(_meteor_pages())
    proc = run(render_tool("meteor"), "http://127.0.0.1:9", port=port)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert _verdicts(proc) == [
        "VERDICT: PASS - meteor dark",
        "VERDICT: PASS - meteor sunlight",
        "VERDICT: PASS - meteor red-night",
    ]


@pytest.mark.parametrize("defect", [
    {"doc": [800, 481]},
    {"back": False},
    {"listen": False},
    {"listenOutsideGallery": False},
    {"noHorizOverflow": False},
    {"unclippedText": False},
    {"maxPhaseLen": 65},
    {"maxNoteLen": 120},
    {"minFontPx": 17},
    {"imageLoaded": False},
    {"detailsVisible": False},
    {"redNightFiltered": False},
    {"statesChecked": 7},
])
def test_meteor_render_fails_on_layout_clip_font_or_filter_defects(devtools, defect):
    port = devtools(_meteor_pages(defect=defect))
    proc = run(render_tool("meteor"), "http://127.0.0.1:9", port=port)
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    assert _verdicts(proc)[-1] == "VERDICT: FAIL - meteor red-night"


# --- Tier A bench C87 render check (Slice 3) --------------------------------------------------

BENCH_TILE_OK = {
    "doc": [800, 480],
    "back": True,
    "hasBenchTile": True,
    "tileName": "Bench (replay)",
    "markText": "NO CLIP",
    "passedMissingFits": True,
    "scrolls": True,
    "tilesWithClippedMeta": 0,
}

BENCH_SCREEN_OK = {
    "doc": [800, 480],
    "back": True,
    "reachedMissing": True,
    "missingRunDisabled": True,
    "missingChipsDisabled": True,
    "reachedDecoded": True,
    "firstEnableCaptured": True,
    "listScrolls": True,
    "scrolledIntoView": True,
    "replayBadgePx": 18,
    "replayMarkInView": True,
    "decodedValueVisible": True,
    "chipsEnabledAfterDecode": True,
    "learnerScrollPreserved": True,
    "runHeight": 76,
    "minChipHeight": 74,
    "controlsFit": True,
    "reachedPassed": True,
    "reachedWarning": True,
    "practiceHollow": True,
    "practiceBorderStyle": "dashed",
    "practiceContrast": 8.5,
    "evidenceFits": True,
    "warningFits": True,
}

BENCH_LOGBOOK_OK = {
    "doc": [800, 480],
    "back": True,
    "scrolls": True,
    "hasPracticeRow": True,
    "distinctMarks": True,
    "practiceFontPx": 18,
    "practiceContrast": 8.5,
}


def _bench_pages(*, defect_kind=None, defect=None):
    pages = {}
    for theme in THEMES:
        tile = {**BENCH_TILE_OK, "theme": theme}
        screen = {**BENCH_SCREEN_OK, "theme": theme}
        book = {**BENCH_LOGBOOK_OK, "theme": theme}
        if theme == "red-night" and defect:
            if defect_kind == "tile":
                tile.update(defect)
            elif defect_kind == "screen":
                screen.update(defect)
            elif defect_kind == "logbook":
                book.update(defect)
        pages[f"measureBenchTile({json.dumps(theme)},"] = tile
        pages[f"measureBenchScreen({json.dumps(theme)},"] = screen
        pages[f"measureBenchLogbook({json.dumps(theme)},"] = book
    return pages


def test_bench_render_check_is_discovered_by_c87():
    checks = {c.name: c for c in discover_checks(RENDER_DIR)}
    assert "bench" in checks
    bench_check = checks["bench"]
    assert bench_check.pages == ("/unit/4", "/unit/4/bench", "/logbook")
    assert bench_check.scratch is False
    assert bench_check.order == 135
    assert "/unit/4/bench" in RENDER_CHECK_PAGES


def test_bench_render_checks_all_three_pages_in_all_three_themes_with_zero_api_calls(devtools):
    api_hits: list[str] = []

    class RecordingConsole(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.startswith("/api/"):
                api_hits.append(f"GET {self.path}")
                self.send_response(403)
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"<html></html>")

        def do_POST(self):
            api_hits.append(f"POST {self.path}")
            self.send_response(403)
            self.end_headers()

        def log_message(self, *_args):
            pass

    srv = HTTPServer(("127.0.0.1", 0), RecordingConsole)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        port = devtools(_bench_pages())
        proc = run(render_tool("bench"), f"http://127.0.0.1:{srv.server_port}", port=port)
        assert proc.returncode == 0, (proc.stdout, proc.stderr)
        expected = [
            f"VERDICT: PASS - bench {part} {theme}"
            for theme in THEMES
            for part in ("tile", "screen", "logbook")
        ]
        assert _verdicts(proc) == expected
        assert api_hits == [], f"render_bench hit target console API: {api_hits}"
    finally:
        srv.shutdown()
        srv.server_close()


def test_bench_render_accepts_run_and_chips_at_touch_floor(devtools):
    floor = {"runHeight": 64, "minChipHeight": 64}
    port = devtools(_bench_pages(defect_kind="screen", defect=floor))
    proc = run(render_tool("bench"), TEST_CONSOLE, port=port)
    assert "VERDICT: PASS - bench screen red-night" in _verdicts(proc), proc.stdout
    assert proc.returncode == 0, (proc.stdout, proc.stderr)


@pytest.mark.parametrize(("defect_kind", "defect", "expected_fail"), [
    ("tile", {"markText": "READY"}, "VERDICT: FAIL - bench tile red-night"),
    ("tile", {"tilesWithClippedMeta": 1}, "VERDICT: FAIL - bench tile red-night"),
    ("tile", {"passedMissingFits": False}, "VERDICT: FAIL - bench tile red-night"),
    ("screen", {"reachedMissing": False}, "VERDICT: FAIL - bench screen red-night"),
    ("screen", {"reachedDecoded": False}, "VERDICT: FAIL - bench screen red-night"),
    ("screen", {"firstEnableCaptured": False}, "VERDICT: FAIL - bench screen red-night"),
    ("screen", {"scrolledIntoView": False}, "VERDICT: FAIL - bench screen red-night"),
    ("screen", {"replayMarkInView": False}, "VERDICT: FAIL - bench screen red-night"),
    ("screen", {"decodedValueVisible": False}, "VERDICT: FAIL - bench screen red-night"),
    ("screen", {"chipsEnabledAfterDecode": False}, "VERDICT: FAIL - bench screen red-night"),
    ("screen", {"learnerScrollPreserved": False}, "VERDICT: FAIL - bench screen red-night"),
    ("screen", {"controlsFit": False}, "VERDICT: FAIL - bench screen red-night"),
    ("screen", {"reachedPassed": False}, "VERDICT: FAIL - bench screen red-night"),
    ("screen", {"reachedWarning": False}, "VERDICT: FAIL - bench screen red-night"),
    ("screen", {"practiceHollow": False}, "VERDICT: FAIL - bench screen red-night"),
    ("screen", {"warningFits": False}, "VERDICT: FAIL - bench screen red-night"),
    ("logbook", {"distinctMarks": False}, "VERDICT: FAIL - bench logbook red-night"),
    ("logbook", {"practiceContrast": 3.2}, "VERDICT: FAIL - bench logbook red-night"),
])
def test_bench_render_fails_on_tile_screen_or_logbook_defects(
    devtools, defect_kind, defect, expected_fail,
):
    port = devtools(_bench_pages(defect_kind=defect_kind, defect=defect))
    proc = run(render_tool("bench"), "http://127.0.0.1:9", port=port)
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    assert expected_fail in _verdicts(proc)


def test_bench_missing_clip_fixture_is_deterministic_even_when_target_has_clip(tmp_path):
    """Codex F6 + F4: populate a real target app with a valid u4-ism-bench clip, assert its
    real /unit/4 tile differs (READY), and confirm missing_clip_unit_html still renders NO CLIP."""
    import hashlib
    import importlib

    from fastapi.testclient import TestClient

    from sigint101.app import create_app
    from sigint101.hardware import RadioProbe

    rec_dir = tmp_path / "populated_recordings"
    rec_dir.mkdir(parents=True, exist_ok=True)
    data = bytes((127, 129, 130, 126, 128, 127))
    meta = {
        "global": {
            "core:version": "1.2.0",
            "core:datatype": "cu8",
            "core:sample_rate": 250000,
            "core:hw": "RTL-SDR",
            "core:license": "https://creativecommons.org/publicdomain/zero/1.0/",
            "core:extensions": [{"name": "sigint101", "version": "1.0.0", "optional": False}],
            "sigint101:source": "Render test clip",
            "sigint101:instrument": "ism",
            "core:sha512": hashlib.sha512(data).hexdigest(),
        },
        "captures": [{
            "core:sample_start": 0,
            "core:frequency": 433920000,
            "core:datetime": "2026-11-28T00:00:00Z",
        }],
        "annotations": [],
    }
    (rec_dir / "u4-ism-bench.sigmf-meta").write_text(json.dumps(meta), encoding="utf-8")
    (rec_dir / "u4-ism-bench.sigmf-data").write_bytes(data)

    populated_app = create_app(
        data_dir=tmp_path / "populated_data",
        recordings_dir=rec_dir,
        probe=lambda: RadioProbe(False, "lsusb", "test"),
    )
    with TestClient(populated_app) as client:
        populated_html = client.get("/unit/4").text
    assert "Bench (replay)" in populated_html
    assert "bench-mark--idle" in populated_html
    assert "READY" in populated_html
    assert "bench-mark--no_clip\" data-bench-mark>NO CLIP" not in populated_html

    render_bench = importlib.import_module("tools.render.render_bench")
    isolated_html = render_bench.missing_clip_unit_html(tmp_path / "isolated")
    assert "Bench (replay)" in isolated_html
    assert "NO CLIP" in isolated_html
    assert "bench-mark--no_clip" in isolated_html
    assert isolated_html != populated_html


def test_bench_render_stub_intercepts_all_bench_and_api_requests_locally():
    """F4: run render_bench.STUB directly under node and confirm zero /api/* or write requests
    ever reach originalFetch while local bench transitions work."""
    import importlib
    render_bench = importlib.import_module("tools.render.render_bench")
    rows = render_bench.fixture_rows()
    assert len(rows) >= 3, "fixture_rows must place >= 2 distractors above matching Acurite-Tower"
    assert rows[-1]["model"] == "Acurite-Tower"
    assert all(r["model"] != "Acurite-Tower" for r in rows[:-1])

    stub_src = render_bench.STUB % (
        json.dumps(rows),
        json.dumps(render_bench.LONG_PASSED_EVIDENCE),
        json.dumps(render_bench.SAVE_WARNING),
    )
    harness = f"""
const assert = require("node:assert/strict");
const leaked = [];
const passthrough = [];
globalThis.location = {{ href: "http://127.0.0.1:9/unit/4/bench" }};
globalThis.window = {{
  fetch: (addr, opts) => {{
    const url = new URL(addr, globalThis.location.href);
    const method = (opts && opts.method) || "GET";
    if (url.pathname.startsWith("/api/") || method !== "GET") {{
      leaked.push(method + " " + url.pathname);
    }} else {{
      passthrough.push(url.pathname);
    }}
    return Promise.resolve(new Response("ok", {{ status: 200 }}));
  }},
  setTimeout: (fn, delay, ...args) => globalThis.setTimeout(fn, delay, ...args),
}};
{stub_src};
(async () => {{
  const r0 = await window.fetch("/api/challenges/4/bench");
  const b0 = await r0.json();
  assert.equal(b0.clip_available, false);
  assert.equal(b0.can_answer, false);

  const r1 = await window.fetch("/api/challenges/4/bench/start", {{ method: "POST" }});
  const b1 = await r1.json();
  assert.equal(b1.can_answer, true);
  assert.equal(b1.decodes.length, {len(rows)});

  const r2 = await window.fetch("/api/challenges/4/bench/answer", {{ method: "POST" }});
  const b2 = await r2.json();
  assert.equal(b2.practice_badge, "PRACTICE");
  assert.equal(b2.save_warning, {json.dumps(render_bench.SAVE_WARNING)});

  const r3 = await window.fetch("/api/hardware");
  assert.equal(r3.status, 503);

  const r4 = await window.fetch("/unit/4", {{ method: "POST" }});
  assert.equal(r4.status, 503);

  await window.fetch("/static/app.css");
  assert.deepEqual(leaked, []);
  assert.deepEqual(passthrough, ["/static/app.css"]);
  console.log(JSON.stringify({{ ok: true }}));
}})().catch((err) => {{ console.error(err); process.exit(1); }});
"""
    res = _run_page_snippet(harness)
    assert res == {"ok": True}


def test_bench_render_stub_fails_when_app_enables_chips_before_scrolling():
    """F1b: instrumenting the chips' disabled setter captures geometry at the exact first-enable
    transition, so a build that enables first and scrolls immediately afterwards FAILS."""
    import importlib
    render_bench = importlib.import_module("tools.render.render_bench")
    rows = render_bench.fixture_rows()
    stub_src = render_bench.STUB % (
        json.dumps(rows),
        json.dumps(render_bench.LONG_PASSED_EVIDENCE),
        json.dumps(render_bench.SAVE_WARNING),
    )
    harness = f"""
const assert = require("node:assert/strict");
function HTMLButtonElement() {{
  this._disabled = true;
}}
Object.defineProperty(HTMLButtonElement.prototype, "disabled", {{
  configurable: true,
  enumerable: true,
  get() {{ return this._disabled; }},
  set(v) {{ this._disabled = Boolean(v); }},
}});
const BOX_TOP = 200, BOX_H = 94, ROW_H = 44;
const listBox = {{
  scrollTop: 0,
  scrollHeight: 132,
  clientHeight: BOX_H,
  getBoundingClientRect: () => ({{ top: BOX_TOP, bottom: BOX_TOP + BOX_H, height: BOX_H }}),
  querySelector(sel) {{
    if (sel === '[data-bench-match="1"]') return matchRow;
    return null;
  }},
}};
const matchRow = {{
  textContent: "REPLAY Acurite-Tower ASK id: 12345 · 16.0 °C · 42% RH 433.952 MHz",
  getBoundingClientRect: () => ({{
    top: BOX_TOP + 2 * ROW_H - listBox.scrollTop,
    bottom: BOX_TOP + 3 * ROW_H - listBox.scrollTop,
    height: ROW_H,
  }}),
  querySelector(sel) {{
    if (sel === ".decoder__read") return {{
      textContent: "id: 12345 · 16.0 °C · 42% RH",
      getBoundingClientRect: () => ({{
        top: BOX_TOP + 2 * ROW_H - listBox.scrollTop + 4,
        bottom: BOX_TOP + 2 * ROW_H - listBox.scrollTop + 26,
        height: 22,
      }}),
    }};
    if (sel === ".logbook-mark--replay") return {{
      textContent: "REPLAY",
      getBoundingClientRect: () => ({{
        top: BOX_TOP + 2 * ROW_H - listBox.scrollTop + 4,
        bottom: BOX_TOP + 2 * ROW_H - listBox.scrollTop + 26,
        height: 22,
      }}),
    }};
    return null;
  }},
}};
globalThis.HTMLButtonElement = HTMLButtonElement;
globalThis.getComputedStyle = () => ({{ fontSize: "18px" }});
globalThis.document = {{
  querySelector(sel) {{
    if (sel === ".bench-replay__list") return listBox;
    return null;
  }},
}};
globalThis.location = {{ href: "http://127.0.0.1:9/unit/4/bench" }};
globalThis.window = {{
  fetch: () => Promise.resolve(new Response("ok", {{ status: 200 }})),
  setTimeout: (fn, d, ...a) => globalThis.setTimeout(fn, d, ...a),
}};
{stub_src};

// Buggy build: enables chip BEFORE scrolling the matching row into view (even synchronously on
// the very next line!).
const chip = new HTMLButtonElement();
chip.hasAttribute = (name) => name === "data-bench-choice";
chip.disabled = false;
listBox.scrollTop = 38;  // Too late: already enabled while row was offscreen!

const captured = globalThis.window.__benchFirstEnable;
console.log(JSON.stringify({{ captured }}));
"""
    out = _run_page_snippet(harness)
    captured = out.get("captured")
    assert captured is not None, "STUB did not install first-enable disabled-setter capture"
    assert captured["scrollTop"] == 0
    assert captured["valueInView"] is False
    assert captured["replayInView"] is False
    bad_metrics = {
        **BENCH_SCREEN_OK,
        "theme": "dark",
        "firstEnableCaptured": True,
        "scrolledIntoView": captured["scrollTop"] > 0,
        "decodedValueVisible": captured["valueInView"],
        "replayMarkInView": captured["replayInView"],
        "chipsEnabledAfterDecode": captured["valueInView"] and captured["replayInView"],
    }
    assert render_bench._screen_ok(bad_metrics, "dark") is False


# --- D-246: seven-pip rail with tuning note, predict/check rows, and observe labels -------------


LESSON_SURFACES_UNCOMMITTED_FITS = {
    "doc": [800, 480],
    "pipCount": 7,
    "railNoOverlap": True,
    "predictFits": True,
    "predictNoticeFits": True,
    "predictWarnText": True,
    "predictBottom": 477,
    "checkFits": True,
    "checkNoticeFits": True,
    "checkBottom": 477,
}

LESSON_SURFACES_COMMITTED_FITS = {
    "doc": [800, 480],
    "committedPredictFits": True,
    "committedPredictBottom": 477,
    "observeCallFits": True,
    "answeredCheckFits": True,
    "answeredCheckBottom": 477,
}


LESSON_SURFACES_CHECK_RETRY_FITS = {
    "doc": [800, 480],
    "checkRetryFits": True,
    "checkRetryBottom": 477,
}


def _lesson_surfaces_pages(
    *, uncommitted_defect=None, late_defect=None, revised_defect=None, check_retry_defect=None
):
    pages = {}
    for theme in THEMES:
        uncomm = {**LESSON_SURFACES_UNCOMMITTED_FITS, "theme": theme}
        late = {**LESSON_SURFACES_COMMITTED_FITS, "theme": theme}
        revised = {**LESSON_SURFACES_COMMITTED_FITS, "theme": theme, "answeredCheckBottom": 0}
        retry = {**LESSON_SURFACES_CHECK_RETRY_FITS, "theme": theme}
        if theme == "red-night":
            uncomm.update(uncommitted_defect or {})
            late.update(late_defect or {})
            revised.update(revised_defect or {})
            retry.update(check_retry_defect or {})
        pages[f"measureUncommittedSurfaces({json.dumps(theme)},"] = uncomm
        pages[f'measureCommittedSurfaces({json.dumps(theme)}, "After reveal:")'] = late
        pages[f'measureCommittedSurfaces({json.dumps(theme)}, "Revised call:")'] = revised
        pages[f"measureCheckRetry({json.dumps(theme)})"] = retry
    return pages


def test_lesson_rail_and_fit_surfaces_pass_in_all_three_themes(devtools):
    port = devtools(_lesson_surfaces_pages())
    proc = run(render_tool("lesson_surfaces"), "http://127.0.0.1:9", port=port)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert _verdicts(proc) == [
        "VERDICT: PASS - lesson-surfaces-uncommitted dark",
        "VERDICT: PASS - lesson-surfaces-late dark",
        "VERDICT: PASS - lesson-surfaces-revised dark",
        "VERDICT: PASS - lesson-surfaces-check-retry dark",
        "VERDICT: PASS - lesson-surfaces-uncommitted sunlight",
        "VERDICT: PASS - lesson-surfaces-late sunlight",
        "VERDICT: PASS - lesson-surfaces-revised sunlight",
        "VERDICT: PASS - lesson-surfaces-check-retry sunlight",
        "VERDICT: PASS - lesson-surfaces-uncommitted red-night",
        "VERDICT: PASS - lesson-surfaces-late red-night",
        "VERDICT: PASS - lesson-surfaces-revised red-night",
        "VERDICT: PASS - lesson-surfaces-check-retry red-night",
    ]


@pytest.mark.parametrize("kind, defect", [
    ("uncommitted", {"railNoOverlap": False}),
    ("uncommitted", {"predictBottom": 481}),
    ("uncommitted", {"checkBottom": 481}),
    ("uncommitted", {"predictNoticeFits": False}),
    ("uncommitted", {"checkNoticeFits": False}),
    ("uncommitted", {"predictWarnText": False}),
    ("late", {"committedPredictFits": False}),
    ("late", {"observeCallFits": False}),
    ("late", {"answeredCheckFits": False}),
    ("late", {"answeredCheckBottom": 481}),
    ("revised", {"observeCallFits": False}),
    ("check-retry", {"checkRetryFits": False}),
    ("check-retry", {"checkRetryBottom": 481}),
])
def test_lesson_rail_and_fit_surfaces_fail_on_overflow_overlap_or_truncation(
    devtools, kind, defect
):
    kwargs = {f"{kind.replace('-', '_')}_defect": defect}
    port = devtools(_lesson_surfaces_pages(**kwargs))
    proc = run(render_tool("lesson_surfaces"), "http://127.0.0.1:9", port=port)
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    assert f"VERDICT: FAIL - lesson-surfaces-{kind} red-night" in _verdicts(proc)


@pytest.mark.parametrize("clipped_stage", ["predict", "check"])
def test_lesson_surfaces_notice_pass_rechecks_chips(clipped_stage):
    """Swapping in the longer unscored notice must fail noticeFits if any chip clips or overlaps."""
    snippet = _page_snippet(render_tool("lesson_surfaces"), "MEASURE_UNCOMMITTED")
    harness = f"""
globalThis.innerWidth = 800;
globalThis.innerHeight = 480;
globalThis.Event = function Event(type, opts) {{
  this.type = type;
  Object.assign(this, opts || {{}});
}};
globalThis.getComputedStyle = el => ({{
  visibility: "visible",
  overflowX: "hidden",
  overflowY: "hidden",
}});
function box(left, top, width, height, extra) {{
  return Object.assign({{
    scrollWidth: width, clientWidth: width, scrollHeight: height, clientHeight: height,
    getBoundingClientRect: () => ({{
      left, top, width, height, right: left + width, bottom: top + height,
    }}),
    getClientRects: () => [{{ left, top, width, height }}],
  }}, extra || {{}});
}}
const noticeText = "Saved progress unavailable — reading in unscored mode";
function makeActionPanel(stageName, radioVal, clipOnNotice) {{
  const status = box(150, 405, 220, 72, {{ textContent: "Not locked in — Next skips your call" }});
  const radio = {{ checked: false, value: radioVal, dispatchEvent() {{}} }};
  const chips = [0, 1, 2].map(i => {{
    const top = 160 + i * 74;
    const base = box(16, top, 768, 68);
    return Object.defineProperties(base, {{
      scrollHeight: {{
        get() {{ return clipOnNotice && i === 2 && status.textContent === noticeText ? 96 : 68; }},
      }},
    }});
  }});
  const btns = [
    box(16, 405, 110, 72),
    box(400, 405, 180, 72),
    box(600, 405, 184, 72),
  ];
  return {{
    hidden: false,
    querySelector(sel) {{
      if (sel.includes('input[type="radio"]')) return radio;
      if (sel === '[data-choice-status]') return status;
      return null;
    }},
    querySelectorAll(sel) {{
      if (sel === '.predict-chip') return chips;
      if (sel === '.predict__actions button') return btns;
      return [];
    }},
  }};
}}
const predict = makeActionPanel("predict", "ptt", {json.dumps(clipped_stage == "predict")});
const check = makeActionPanel("check", "thin", {json.dumps(clipped_stage == "check")});
const pips = Array.from({{ length: 7 }}, (_, i) => box(10 + i * 28, 72, 24, 24));
const steps = Object.assign(box(10, 70, 210, 32), {{
  querySelectorAll: sel => sel === '.rail-pip' ? pips : [],
}});
const rail = box(0, 66, 800, 40);
const gate = box(240, 72, 200, 24);
const tuning = Object.assign(box(460, 72, 320, 24), {{ hidden: true }});
const tuningHead = {{ textContent: "" }};
const tuningWhy = {{ textContent: "" }};
const app = {{ dataset: {{ theme: "dark" }} }};
globalThis.document = {{
  documentElement: {{ scrollWidth: 800, scrollHeight: 480 }},
  querySelector(sel) {{
    return ({{
      '.app': app,
      '.rail': rail,
      '.rail__steps': steps,
      '.rail__gate': gate,
      '[data-lesson-tuning]': tuning,
      '[data-lesson-tuning-head]': tuningHead,
      '[data-lesson-tuning-why]': tuningWhy,
      '.stage-panel[data-stage="predict"]': predict,
      '.stage-panel[data-stage="check"]': check,
    }}[sel] || null);
  }},
  querySelectorAll(sel) {{
    return sel === '.stage-panel' ? [predict, check] : [];
  }},
}};
{snippet}
console.log(JSON.stringify(measureUncommittedSurfaces("dark", "Long reason", noticeText)));
"""
    measured = _run_page_snippet(harness)
    assert measured["predictFits"] is True
    assert measured["checkFits"] is True
    if clipped_stage == "predict":
        assert measured["predictNoticeFits"] is False
        assert measured["checkNoticeFits"] is True
    else:
        assert measured["predictNoticeFits"] is True
        assert measured["checkNoticeFits"] is False
