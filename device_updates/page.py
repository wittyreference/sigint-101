# ABOUTME: Serve one local update conversation independently of the course and its browser.
# ABOUTME: Only the actions on the current screen are accepted, under a fresh random path.
import os
import secrets
import subprocess
import threading
import time
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import datetime
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import switch
from .fetch import FAILURES, git, recheck

BROWSER_GRACE = 60
UNIT = "device-updates-page"
RESULTS = {
    "updated": "Updated.",
    "back": "You have the version from before.",
    "failed": "The update didn't start. You have the version from before.",
    "broken": "The course doesn't start",
    "interrupted": "Finish going back first.",
    "low": "Plug it in first.",
    "no room": "There is an update, but not enough room for it.",
    "open": "Exit SIGINT 101 first.",
    "invalid": "This update can't be used.",
    "different filesystems": "A copy of your progress can't be put back on this device.",
    "renameat2 unavailable": "This device can't put your saved progress back.",
    None: "Try again in a few minutes.",
}
STEPS = (
    "Stopping the course",
    "Keeping a copy of your progress",
    "Trying the new version",
    "Switching over",
)
CLOSE = ("close", "Close")
BACK = ("back", "Go back")
START = ("close", "Start")


@dataclass(frozen=True)
class Screen:
    title: str
    lines: tuple = ()
    buttons: tuple = (CLOSE,)
    notes: tuple = ()
    working: bool = False
    detail: str = ""
    return_to_menu: bool = False
    stay: bool = False


def date(stamp):
    day = datetime.fromtimestamp(float(stamp))
    return day.strftime("%-d %B" if day.year == datetime.now().year else "%-d %b %Y")


def offer(info, menu=False):
    return Screen(
        "An update is ready.",
        ("Your progress stays. You can go back.",),
        (("later", "Not now"), ("yes", "Yes, update")),
        info["says"],
        detail=f"Version {info['number']}",
        return_to_menu=menu,
    )


def progress_label(stamp):
    return "Progress of " + date(stamp)


def choices(s, note, interrupted=False, menu=False):
    buttons = [("today", "Today's progress")]
    if note.get("before") and switch.can_restore(s) and (s.copies / note["before"]).is_dir():
        stamp = int(note["before"].rsplit("-", 1)[1]) / 1e9
        buttons.append(("older", progress_label(stamp)))
    title = "Going back was interrupted" if interrupted else "Go back"
    return Screen(
        title,
        (
            "The version from before doesn't show:"
            if note.get("missing")
            else "Choose which progress to use.",
            "The older copy leaves out later work. That work is kept."
            if len(buttons) > 1
            else "Your progress is kept.",
        ),
        tuple(buttons),
        note.get("missing", ()),
        stay=interrupted,
        return_to_menu=menu,
    )


def menu_screen(s, note, info):
    current = s.current()
    folder = s.versions / current if current else Path(s.config()["first_folder"])
    version = "Version " + current.split("-")[0] if current else "First version"
    try:
        version += "  ·  " + date(git(folder, "log", "-1", "--format=%ct").strip())
    except FAILURES:
        pass
    looked = "Never"
    if "looked" in note:
        looked = datetime.fromtimestamp(note["looked"]).strftime("%d %b %Y at %H:%M")
    lines = [version, "Last checked  ·  " + looked]
    if note.get("interrupted"):
        lines.append(RESULTS["interrupted"])
        return Screen("Updates", tuple(lines), (BACK,))
    buttons = []
    if note.get("problem") == "no room" or (info and not s.room(switch.progress(s))):
        lines.append(RESULTS["no room"])
    elif info:
        lines.append(f"Version {info['number']} is ready.")
        buttons.append(("review", "See update"))
    elif note.get("waiting"):
        lines.append(RESULTS["invalid"])
    else:
        lines.append("No update is waiting.")
    if current:
        buttons.insert(0, BACK)
    return Screen("Updates", tuple(lines), tuple(buttons) or (CLOSE,))


def working(step):
    return Screen(
        "Updating.",
        (
            "This takes a few minutes. If the power goes, nothing is lost.",
            f"{step} of 4  ·  {STEPS[step - 1]}",
        ),
        (),
        working=True,
    )


def waiting_info(s, note):
    if note.get("waiting") and not note.get("interrupted"):
        try:
            return recheck(s, note["waiting"])
        except FAILURES:
            pass


def initial(s, menu):
    if not menu:
        return switch.at_start(s)
    with s.lock() as held:
        if not held:
            return
        note = switch.recover(s)
        if switch.course_open(s):
            return dict(status="open", note=note)
        status = "interrupted" if note.get("interrupted") else "menu"
        return dict(status=status, note=note, info=waiting_info(s, note))


def identity(s):
    return s.current(), switch.progress(s).stat().st_ino


def recovered(s, before, startup=False):
    stay = not startup
    # An exception can come after either the switch or the progress exchange.
    fallback = Screen("That didn't work. Try again.", stay=stay)
    try:
        with s.lock(timeout=1 if startup else 10) as held:
            if not held and startup:
                return None, False
            if held:
                note = switch.recover(s)
                if note.get("interrupted"):
                    return choices(s, note, True), False
                if not switch.answers(s, s.current()):
                    return broken(s), False
                if before is not None and identity(s) == before:
                    return Screen(
                        "That didn't work. Your version and your progress are as before.",
                        buttons=(START,),
                        stay=stay,
                    ), False
                return Screen(
                    "Check your progress in the course.", buttons=(START,), stay=stay
                ), True
    except Exception:
        # Even recovery can fail, for example when the disk is full.
        pass
    return fallback, False


def broken(s):
    if s.current():
        return Screen(
            RESULTS["broken"],
            ("Tap Go back. You get the version from before, and your progress stays.",),
            (BACK,),
            stay=True,
        )
    return Screen(
        RESULTS["broken"],
        (
            "Switch the device off and on again. "
            "If that doesn't help, ask the person who gave it to you.",
        ),
        stay=True,
    )


def result_screen(s, result, menu=False):
    if result == "low":
        message = "Nothing has changed."
        if not menu:
            message += " The update asks again at the next start."
        return Screen(RESULTS[result], (message,), stay=True)
    if result == "broken":
        return broken(s)
    if result == "updated":
        return Screen(
            RESULTS[result],
            ("If something is wrong: Exit SIGINT 101, then Menu, Education, Updates, Go back.",),
            (START,),
        )
    return Screen(
        RESULTS[result], buttons=(START if result == "back" else CLOSE,), stay=result != "back"
    )


class Session:
    def __init__(self, s, menu, state):
        self.store = s
        self.menu = menu
        self.note = state["note"]
        self.info = state.get("info")
        self.start_course = False
        self.lock = threading.Lock()
        self.done = threading.Event()
        self.answer_seconds = s.config()["answer_seconds"]
        self.restart_at = None
        self.sequence = 0
        match state["status"]:
            case "error":
                self.screen = state["screen"]
            case "menu":
                self.screen = menu_screen(s, self.note, self.info)
            case "ready":
                self.screen = offer(self.info)
            case "broken":
                self.screen = broken(s)
            case "interrupted":
                self.screen = choices(s, self.note, True, menu)
            case "open":
                self.screen = Screen(RESULTS["open"])
            case _:
                raise ValueError("unknown startup state")

    @property
    def screen(self):
        return self._screen

    @screen.setter
    def screen(self, screen):
        self._screen = screen
        self.sequence += 1
        self.drawn = False
        self.deadline = time.monotonic() + self.answer_seconds + BROWSER_GRACE

    def tap(self, action):
        s = self.store
        if self.done.is_set():
            return False
        if action == f"drawn/{self.sequence}":
            if not self.drawn:
                self.drawn = True
                self.restart_at = None
                self.deadline = time.monotonic() + self.answer_seconds
            return True
        if action not in actions(self.screen):
            return False
        self.restart_at = None
        if action == "close":
            if START in self.screen.buttons:
                self.start_course = True
            self.done.set()
        elif action == "later":
            with s.lock() as held:
                if held:
                    note = s.state()
                    note["deferred"] = time.time()
                    s.save(note)
            self.done.set()
        elif action == "review":
            self.screen = offer(self.info, menu=True)
        elif action == "menu":
            self.screen = menu_screen(s, self.note, self.info)
        elif action == "back" and (self.note.get("interrupted") or self.note.get("missing")):
            self.screen = choices(s, self.note, bool(self.note.get("interrupted")), self.menu)
        else:
            self.screen = (
                working(1)
                if action == "yes"
                else Screen("Going back", ("Your progress is being kept.",), (), working=True)
            )
            threading.Thread(target=self.change, args=(action,)).start()
        return True

    def report(self, step):
        with self.lock:
            self.screen = working(step)

    def change(self, action):
        s = self.store
        before = None
        try:
            before = identity(s)
            if action == "yes":
                result = switch.update(s, report=self.report)
            else:
                first = not self.note.get("previous") and not self.note.get("interrupted")
                result = switch.back(s, action == "older", first)
            self.start_course = result in ("updated", "back")
            screen = result_screen(s, result, self.menu)
        except Exception:
            screen, self.start_course = recovered(s, before)
        with self.lock:
            try:
                self.note = s.state()
            except Exception:
                pass  # Keep the last note and show the result.
            if self.menu and (BACK in screen.buttons or "today" in actions(screen)):
                self.info = waiting_info(s, self.note)
                screen = replace(screen, return_to_menu=True)
            self.screen = screen

    def start_browser(self, url, *, retry=False):
        self.url = url
        launch(self.store, url)
        first_draw = time.monotonic() + self.answer_seconds
        self.restart_at = None if retry else first_draw
        self.deadline = first_draw + BROWSER_GRACE

    def wait(self):
        probe = time.monotonic() + 2
        closed = False
        while not self.done.wait(0.05):
            if not closed and time.monotonic() >= probe:
                try:
                    result = subprocess.run(
                        [
                            "systemctl",
                            "--user",
                            "show",
                            "-p",
                            "ActiveState",
                            "--value",
                            UNIT + ".service",
                        ],
                        stdout=subprocess.PIPE,
                        timeout=2,
                    )
                    closed = result.returncode == 0 and result.stdout.strip() in (
                        b"inactive",
                        b"failed",
                    )
                except (OSError, subprocess.SubprocessError):
                    pass
                probe = time.monotonic() + 2
            with self.lock:
                if self.done.is_set() or self.screen.working:
                    continue
                now = time.monotonic()
                if not closed and self.restart_at is not None and now >= self.restart_at:
                    stop_browser()
                    self.start_browser(self.url, retry=True)
                    probe = time.monotonic() + 2
                    continue
                expired = (not self.drawn or not self.screen.stay) and now >= self.deadline
                if closed or expired:
                    self.done.set()


def actions(screen):
    if screen.working:
        return set()
    allowed = {"close", *(name for name, _ in screen.buttons)}
    if screen.return_to_menu:
        allowed.add("menu")
    return allowed


STYLE = """
@font-face{font-family:PT;src:url(ptmono-latin.woff2)}
@font-face{font-family:Russo;src:url(russoone-latin.woff2)}
*{box-sizing:border-box}
body{margin:0;background:#040806;color:#2ee66a;font:20px/1.2 PT,monospace;
 text-shadow:0 0 4px #2ee66a59;display:grid;height:480px;grid-template-rows:78px 1fr 96px}
header,footer{display:flex;align-items:center;gap:24px;padding:0 16px}
header{background:#07110b;border-bottom:4px double #1a7e3f;letter-spacing:2px}
header span{margin-left:auto;letter-spacing:0}
h1{font:30px Russo,sans-serif;margin:0;letter-spacing:0}
main{align-self:center;text-align:center;padding:0 16px;min-width:0}
p{margin:12px 0;overflow-wrap:anywhere}
article{text-align:left;border-left:4px double #1a7e3f;padding-left:12px;
 white-space:pre-wrap;overflow-wrap:anywhere;line-height:21px}
section~p{margin:0;line-height:22px}
section+p{margin-top:8px}
article.compact{word-break:break-all;white-space:break-spaces}
article.wide{width:200%;transform-origin:left;transform:scaleX(.5)}
section{overflow:clip}
section.relaxed article{text-wrap:balance;font-size:24px;line-height:1.3;padding:6px 16px}
section.relaxed+p{margin-top:30px}
button{font:22px PT,monospace;color:inherit;background:#07110b;border:4px double;
 height:76px;flex:1;min-width:0;touch-action:manipulation}
header button{flex:0 0 124px;height:72px;font-size:20px}
button:disabled{color:#1a7e3f}
button:focus-visible{outline:3px solid #9affc3;outline-offset:2px}
button[value=yes],button:last-child:not([value=close]):only-child,button.start{
 background:#2ee66a;color:#03140a}
button:active{background:#9affc3;color:#03140a}
main:not(:has(article)){font-size:24px;line-height:1.45}
"""
SCRIPT = """
// Keep word boundaries unless they cost a fourth row in a release note.
function fit() {
  const section = document.querySelector('section');
  if (!section) return;
  section.classList.add('relaxed');
  if (section.parentElement.offsetHeight <= 306) return;
  section.classList.remove('relaxed');
  for (const note of document.querySelectorAll('article')) {
    if (note.offsetHeight > 63) note.classList.add('compact');
    if (note.offsetHeight > 63) note.classList.add('wide');
  }
}
async function drawn() {
  const body = document.body;
  await document.fonts.ready;
  if (body !== document.body) return;
  fit();
  // Allow a paint between fitting the text and starting the answer clock.
  requestAnimationFrame(() => requestAnimationFrame(() => {
    if (body === document.body && !body.hasAttribute('data-working')) {
      fetch('drawn/' + body.dataset.sequence, {method:'POST'}).catch(() => {});
    }
  }));
}
drawn();
let busy = false;
async function refresh(action) {
  if (busy) return;
  busy = true;
  try {
    const response = await fetch(action || './', {method:action ? 'POST':'GET'});
    if (!response.ok) return location.reload();
    const doc = new DOMParser().parseFromString(await response.text(), 'text/html');
    document.body.replaceWith(doc.body);
    drawn();
  } catch {
    setTimeout(() => location.reload(), 1000);
  } finally { busy = false; }
}
document.addEventListener('click', e => {
  if (e.target.matches('button')) refresh(e.target.value);
});
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') document.querySelector('button[value=later]')?.click();
});
setInterval(() => { if (document.querySelector('[data-working]')) refresh(); }, 1000);
"""


def render(screen, sequence=1):
    def button(action, label):
        style = ' class="start"' if label == "Start" else ""
        return f'<button value="{escape(action)}"{style}>{escape(label)}</button>'

    back = (
        button("menu" if screen.return_to_menu else "close", "Back")
        if (
            (screen.return_to_menu or screen.title == "Updates")
            and CLOSE not in screen.buttons
            and START not in screen.buttons
        )
        else ""
    )
    if screen.working:
        back = "<button disabled>Back</button>"
    title = screen.title if len(screen.title) <= 32 else "Updates"
    lines = screen.lines if title == screen.title else (screen.title, *screen.lines)
    notes = "".join(f"<article>{escape(line)}</article>" for line in screen.notes)
    if notes:
        if "today" in actions(screen):
            notes = escape(lines[0]) + notes
            lines = lines[1:]
        notes = f"<section>{notes}</section>"
    content = "".join(f"<p>{escape(line)}</p>" for line in lines)
    buttons = "".join(button(*pair) for pair in screen.buttons)
    flag = " data-working" if screen.working else ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Updates</title><link rel="stylesheet" href="style"><script defer src="script"></script>
</head><body{flag} data-sequence="{sequence}"><header>{back}<h1>{escape(title)}</h1>
<span>{escape(screen.detail)}</span></header>
<main>{notes}{content}</main><footer>{buttons}</footer></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Keep the random path out of the journal.

    def do_GET(self):
        server = self.server
        if (
            self.headers.get_all("Host") != [server.host]
            or not self.path.startswith(server.prefix)
            or self.requestline.split()[1] != self.path
        ):
            return self.send_error(404)
        route = self.path[len(server.prefix) :]
        session = server.session
        mime = "text/html; charset=utf-8"
        if self.command == "POST":
            with session.lock:
                try:
                    if not session.tap(route):
                        return self.send_error(404)
                except Exception:
                    session.screen = Screen("That didn't work. Try again.", stay=True)
                data = render(session.screen, session.sequence).encode()
        elif not route:
            with session.lock:
                data = render(session.screen, session.sequence).encode()
        elif route == "style":
            mime, data = "text/css", STYLE.encode()
        elif route == "script":
            mime, data = "text/javascript", SCRIPT.encode()
        elif route in ("ptmono-latin.woff2", "russoone-latin.woff2"):
            try:
                data = (server.fonts / route).read_bytes()
                mime = "font/woff2"
            except OSError:
                return self.send_error(404)
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; style-src 'self'; script-src 'self'; "
            "font-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
            "base-uri 'none'; form-action 'none'",
        )
        self.end_headers()
        self.wfile.write(data)

    do_POST = do_GET


class Server(ThreadingHTTPServer):
    def __init__(self, session):
        self.session = session
        self.fonts = Path(session.store.config()["first_folder"]) / "sigint101/static/fonts"
        super().__init__(("127.0.0.1", 0), Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.prefix = "/" + secrets.token_urlsafe(32) + "/"
        self.url = "http://" + self.host + self.prefix


def launch(s, url):
    subprocess.run(
        [
            "systemd-run",
            "--user",
            "--unit=" + UNIT,
            "--collect",
            *(
                f"--setenv={key}={os.environ[key]}"
                for key in ("WAYLAND_DISPLAY", "XDG_RUNTIME_DIR")
                if key in os.environ
            ),
            "chromium",
            "--kiosk",
            "--start-fullscreen",
            "--ozone-platform=wayland",
            f"--user-data-dir={s.root / 'browser'}",
            "--app=" + url,
            "--window-position=0,0",
            "--window-size=800,480",
            "--noerrdialogs",
            "--disable-infobars",
            "--no-first-run",
            "--disable-session-crashed-bubble",
            "--disable-features=TranslateUI",
            "--disk-cache-size=1",
            "--password-store=basic",
        ],
        check=True,
        timeout=10,
    )


def stop_browser():
    subprocess.run(["systemctl", "--user", "stop", UNIT + ".service"], timeout=10)


def open_course():
    subprocess.Popen(["/usr/local/bin/sigint101-course", "open"])


def show(s, menu=False):
    with s.page_lock() as free:
        if not free:
            return
        before = None
        try:
            before = identity(s)
            state = initial(s, menu)
            if not state:
                return
            session = Session(s, menu, state)
        except Exception:
            screen, changed = recovered(s, before, startup=not menu)
            if screen is None:
                return
            session = Session(s, menu, dict(status="error", screen=screen, note=s.state()))
            session.start_course = changed
        with Server(session) as server:
            thread = threading.Thread(target=server.serve_forever, args=(0.05,))
            thread.start()
            try:
                with session.lock:
                    session.start_browser(server.url)
                session.wait()
            except (OSError, subprocess.SubprocessError):
                return
            finally:
                server.shutdown()
                thread.join()
                with suppress(OSError, subprocess.SubprocessError):
                    stop_browser()
        if menu and session.start_course:
            open_course()
