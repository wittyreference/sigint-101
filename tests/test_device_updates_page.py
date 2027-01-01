# ABOUTME: Drive the desktop updater over HTTP with a signed release and a running course.
# ABOUTME: Replace only the desktop launchers, using a temporary home and real switch operations.
import ast
import html
import http.client
import inspect
import queue
import subprocess
import threading
import time
from contextlib import contextmanager
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

from device_updates import page, switch
from device_updates.fetch import look
from tests.test_device_updates_fetch import device, publish  # noqa: F401
from tests.test_device_updates_switch import ctl, ready  # noqa: F401


@contextmanager
def desktop(s, patch, menu=False, clock=None):
    urls = queue.Queue()
    opened = []

    def launch(store, url):
        if clock:
            clock.calls.append(("start", clock.now))
            if clock.fail == "start" and len(clock.calls) > 1:
                raise OSError
            clock.now += clock.launch_time
        urls.put(url)
        if clock and len(clock.calls) > 1:
            clock.restarted.set()

    def stop():
        if clock:
            clock.calls.append(("stop", clock.now))
            if clock.fail == "stop" and len(clock.calls) == 2:
                raise subprocess.TimeoutExpired("stop", 10)
            clock.stopped.set()

    patch.setattr(page, "launch", launch)
    patch.setattr(page, "stop_browser", stop)
    patch.setattr(page, "open_course", lambda: opened.append(True))
    run = subprocess.run

    def running(cmd, **kwargs):
        # No browser is started here, so its unit is played as running.
        if cmd[:3] == ["systemctl", "--user", "show"] and page.UNIT + ".service" in cmd:
            return subprocess.CompletedProcess(cmd, 0, b"active")
        return run(cmd, **kwargs)

    patch.setattr(subprocess, "run", running)
    thread = threading.Thread(target=page.show, args=(s, menu), daemon=True)
    thread.start()
    url = urlsplit(urls.get(timeout=5))
    assert url.hostname == "127.0.0.1" and len(url.path) >= 32

    def send(action="", method=None, host=None, status=200):
        conn = http.client.HTTPConnection(url.netloc, timeout=3)
        try:
            conn.request(
                method or ("POST" if action else "GET"),
                url.path + action,
                headers={"Host": host or url.netloc},
            )
            response = conn.getresponse()
            assert response.status == status
            if status == 200:
                assert "default-src 'none'" in response.getheader("Content-Security-Policy")
            return response.read().decode()
        finally:
            conn.close()

    try:
        yield send, opened
    finally:
        if thread.is_alive():
            try:
                send("close")
            except (OSError, AssertionError):
                pass  # It is ending by itself; the join says whether it does.
        thread.join(30)
        assert not thread.is_alive()


def finish(send):
    for _ in range(200):
        body = send()
        if "data-working" not in body:
            return body
        threading.Event().wait(0.02)
    pytest.fail("still working")


def test_yes_and_timer(ready, monkeypatch):  # noqa: F811
    s = ready
    with desktop(s, monkeypatch) as (send, _):
        body = send()
        assert "An update is ready." in body and "Read" in body
        assert body.index("Not now") < body.index("Yes, update")
        with s.lock(0) as held:
            assert held
        publish(s, 2)
        look(s, 90000)
        assert s.state()["waiting"] == s.version
        assert "Updating." in send("yes")
        assert "Updated." in finish(send)
        assert s.current() == s.version
    with desktop(s, monkeypatch, True) as (send, opened):
        assert "Go back" in send()
        send("back")
        assert "Start" in finish(send)
        assert not s.current()
    assert opened == [True]


def test_post_only_and_defer(ready, monkeypatch):  # noqa: F811
    s = ready
    with desktop(s, monkeypatch) as (send, _):
        send("yes", host="elsewhere.invalid", status=404)
        send("../yes", status=404)
        send("yes", method="GET", status=404)
        send("older", status=404)
        assert not s.current() and "Not now" in send()
        send("later")
    assert switch.at_start(s) is None
    now = s.state()["deferred"]
    monkeypatch.setattr(time, "time", lambda: now - 100)
    assert switch.at_start(s) is None and s.state()["deferred"] == now - 100
    monkeypatch.setattr(time, "time", lambda: now - 100 + 7 * 86400)
    assert switch.at_start(s)["status"] == "ready"


@pytest.fixture
def clock(monkeypatch):
    clock = SimpleNamespace(now=0, time=time.time)
    clock.calls = []
    clock.launch_time = 0
    clock.fail = None
    clock.restarted = threading.Event()
    clock.stopped = threading.Event()
    clock.monotonic = lambda: clock.now
    monkeypatch.setattr(page, "time", clock)
    wait = page.Session.wait

    def watch(session):
        clock.session = session
        wait(session)

    monkeypatch.setattr(page.Session, "wait", watch)
    return clock


def test_late_browser(ready, monkeypatch, clock):  # noqa: F811
    with desktop(ready, monkeypatch, clock=clock) as (send, _):
        assert "Not now" in send()
        clock.now = 1
        assert clock.restarted.wait(1)
        send()
        clock.now = 61.5
        assert not clock.session.done.wait(0.1)
        send("drawn/1")
        assert clock.session.deadline == 62.5
        clock.now = 62.5
        assert clock.session.done.wait(1)
    assert switch.at_start(ready)["status"] == "ready"


def test_missing_browser(ready, monkeypatch, clock):  # noqa: F811
    with desktop(ready, monkeypatch, clock=clock) as (send, _):
        send()
        assert clock.session.deadline == 61
        clock.now = 1
        assert clock.restarted.wait(1)
        send()
        clock.now = 61.9
        assert not clock.session.done.wait(0.15)
        clock.now = 62
        assert clock.session.done.wait(1)
    assert clock.calls == [("start", 0), ("stop", 1), ("start", 1), ("stop", 62)]


def test_first_drawing_prevents_restart(ready, monkeypatch, clock):  # noqa: F811
    clock.launch_time = 3
    with desktop(ready, monkeypatch, True, clock) as (send, _):
        send()
        assert clock.session.deadline == 64
        send("drawn/1")
        send("review")
        clock.now = 4
        assert not clock.session.done.wait(0.15)
        clock.now = 64
        assert clock.session.done.wait(1)
    assert clock.calls == [("start", 0), ("stop", 64)]


@pytest.mark.parametrize("failure", ["stop", "start"])
def test_restart_failure(ready, monkeypatch, clock, failure):  # noqa: F811
    clock.fail = failure
    with desktop(ready, monkeypatch, clock=clock) as (send, _):
        send()
        clock.now = 1
        assert clock.stopped.wait(1)
    expected = [("start", 0), ("stop", 1)]
    if failure == "start":
        expected.append(("start", 1))
    assert clock.calls == [*expected, ("stop", 1)]


def test_drawn_once_per_screen(ready, monkeypatch, clock):  # noqa: F811
    with desktop(ready, monkeypatch, True) as (send, _):
        send("drawn/1")
        clock.now = 0.5
        send("drawn/1")
        assert clock.session.deadline == 1
        assert "Not now" in send("review")
        send("drawn/1", status=404)
        assert clock.session.deadline == 61.5
        send("drawn/2")
        assert clock.session.deadline == 1.5
        assert "Not now" in send()


def test_drawn_requires_local_post(ready, monkeypatch, clock):  # noqa: F811
    with desktop(ready, monkeypatch) as (send, _):
        send("drawn/1", host="elsewhere.invalid", status=404)
        send("drawn/1", method="GET", status=404)
        assert clock.session.deadline == 61
        send("drawn/1")
        assert clock.session.deadline == 1


def test_tap_before_draw(ready, monkeypatch, clock):  # noqa: F811
    with desktop(ready, monkeypatch, True, clock) as (send, _):
        send("yes", status=404)
        assert clock.session.restart_at is not None
        send("review")
        assert clock.session.restart_at is None


@pytest.mark.parametrize("startup", [True, False])
def test_interrupted_without_answer(ready, monkeypatch, startup):  # noqa: F811
    note = dict(interrupted=True, before="before-1-1")
    (ready.copies / note["before"]).mkdir()
    monkeypatch.setattr(switch, "recover", lambda s: note)
    monkeypatch.setattr(ready, "current", lambda: "2-0123456789ab")
    monkeypatch.setattr(switch, "answers", lambda *args: pytest.fail("waited for answer"))
    if startup:
        assert switch.at_start(ready)["status"] == "interrupted"
    else:
        screen, changed = page.recovered(ready, None)
        assert not changed and {"today", "older"} <= set(page.actions(screen))


@pytest.mark.parametrize("menu", [True, False])
def test_battery(ready, monkeypatch, menu):  # noqa: F811
    battery = ready.home / "battery"
    low = '{"present":true,"percent":29,"charging":false}'
    battery.write_text(low)
    assert switch.at_start(ready) is None
    battery.write_text('{"present":false}')
    with desktop(ready, monkeypatch, menu) as (send, _):
        if menu:
            send("review")
        battery.write_text(low)
        send("yes")
        body = finish(send)
        assert "Plug it in first." in body and "Nothing has changed." in body
        assert ("The update asks again at the next start." in body) == (not menu)
        assert not ready.current()
    ctl("stop")
    assert not switch.battery(ready, 0.03)


def test_escaped(ready, monkeypatch):  # noqa: F811
    result = switch.at_start(ready)
    result["info"].update(number="<i>1</i>", says=["<script>bad</script>"])
    monkeypatch.setattr(switch, "at_start", lambda s: result)
    with desktop(ready, monkeypatch) as (send, _):
        body = send()
        assert "&lt;i&gt;1" in body and "&lt;script&gt;bad" in body


def test_result_coverage():
    # Include both arms of conditional returns, and bare lock misses.
    words = set()
    for fn in (switch.update, switch.back, switch.change, switch.install, switch.go_back):
        for node in ast.walk(ast.parse(inspect.getsource(fn))):
            if isinstance(node, ast.Return):
                if node.value is None:
                    words.add(None)
                else:
                    words.update(
                        v.value
                        for v in ast.walk(node.value)
                        if isinstance(v, ast.Constant) and type(v.value) is not bool
                    )
    assert words == set(page.RESULTS)


@pytest.mark.parametrize("alive", [True, False])
def test_exception(ready, monkeypatch, alive):  # noqa: F811
    def crash(s, **kwargs):
        if not alive:
            ctl("stop")
        raise OSError

    with desktop(ready, monkeypatch) as (send, _):
        monkeypatch.setattr(switch, "update", crash)
        send("yes")
        body = finish(send)
        assert ("Your version and your progress are as before." in body) == alive
        if not alive:
            assert "The course doesn't start" in html.unescape(body)
        assert "Start" in body or "Close" in body


@pytest.mark.parametrize("older", [False, True])
def test_missing(ready, monkeypatch, older):  # noqa: F811
    s = ready
    assert switch.update(s) == "updated"
    s.save(dict(s.state(), missing=["Lesson <4>"]))
    data = s.first / "data/save"
    data.write_text("today")
    with desktop(s, monkeypatch, True) as (send, _):
        body = send("back")
        assert "Lesson &lt;4&gt;" in body and "Progress of" in body
        send("older" if older else "today")
        assert "Start" in finish(send)
        assert data.read_text() == ("mine" if older else "today")


def test_every_result_over_http(ready, monkeypatch):  # noqa: F811
    from html import unescape

    for word, message in page.RESULTS.items():
        with desktop(ready, monkeypatch) as (send, _):
            monkeypatch.setattr(switch, "update", lambda s, report: word)
            send("yes")
            assert message in unescape(finish(send))


def test_steps(ready, monkeypatch):  # noqa: F811
    seen = queue.Queue()
    advance = threading.Event()
    report = page.Session.report

    def pause(session, step):
        report(session, step)
        advance.clear()
        seen.put(step)
        assert advance.wait(3)

    monkeypatch.setattr(page.Session, "report", pause)
    with desktop(ready, monkeypatch) as (send, _):
        send("yes")
        for step, label in enumerate(page.STEPS, 1):
            assert seen.get(timeout=3) == step
            assert label in send()
            send("yes", status=404)
            advance.set()
        assert "Updated." in finish(send)


def test_menu_states(ready, monkeypatch):  # noqa: F811
    s = ready
    s.save(dict(s.state(), deferred=time.time()))
    assert switch.at_start(s) is None
    with desktop(s, monkeypatch, True) as (send, _):
        assert "Last checked" in send() and "First version" in send()
        assert "An update is ready." in send("review")
        assert "See update" in send("menu")
    s.save(dict(s.state(), problem="no room"))
    with desktop(s, monkeypatch, True) as (send, _):
        assert page.RESULTS["no room"] in send()
        send("yes", status=404)
    monkeypatch.setattr(switch, "course_open", lambda s: True)
    with desktop(s, monkeypatch, True) as (send, _):
        assert "Exit SIGINT 101 first." in send()
        send("back", status=404)


def test_interrupted(ready, monkeypatch):  # noqa: F811
    s = ready
    assert switch.update(s) == "updated"
    s.save(dict(s.state(), interrupted={"kind": "back", "to": None}, missing=["Lesson one"]))
    with desktop(s, monkeypatch) as (send, _):
        body = send()
        assert "Going back was interrupted" in body and "Lesson one" in body
        send("today")
        assert "Start" in finish(send)
        assert not s.current()


def test_broken(ready, monkeypatch):  # noqa: F811
    s = ready
    assert switch.update(s) == "updated"
    ctl("stop")
    with desktop(s, monkeypatch) as (send, _):
        assert "Go back" in send()
        send("back")
        assert "Start" in finish(send)
        assert not s.current()


def test_failure_after_change(ready, monkeypatch):  # noqa: F811
    update = switch.update

    def crash(s, report):
        assert update(s, report) == "updated"
        raise OSError

    monkeypatch.setattr(switch, "update", crash)
    with desktop(ready, monkeypatch, True) as (send, opened):
        send("review")
        send("yes")
        body = finish(send)
        assert "as before" not in body and ready.current() == ready.version
    assert opened


def test_start_exception(ready, monkeypatch, clock):  # noqa: F811
    def crash(s):
        raise OSError

    monkeypatch.setattr(switch, "at_start", crash)
    with desktop(ready, monkeypatch) as (send, _):
        assert "Your version and your progress are as before." in send()
        send("drawn/1")
        clock.now = 1
        assert clock.session.done.wait(1)


@pytest.mark.parametrize("working", [False, True])
def test_browser_exit(ready, monkeypatch, clock, working):  # noqa: F811
    with monkeypatch.context() as patch, desktop(ready, patch, True) as (send, _):
        send()
        clock.session.screen = page.broken(ready)
        send("drawn/2")
        calls = []

        def probe(cmd, **kwargs):
            assert page.UNIT + ".service" in cmd and kwargs["timeout"] <= 2
            calls.append(clock.now)
            if len(calls) == 1:
                raise subprocess.TimeoutExpired(cmd, 1)
            if len(calls) == 2:
                raise OSError
            if len(calls) == 3:
                return subprocess.CompletedProcess(cmd, 1, b"")
            return subprocess.CompletedProcess(cmd, 0, b"inactive")

        patch.setattr(subprocess, "run", probe)
        for now in (2, 4, 6):
            clock.now = now
            assert not clock.session.done.wait(0.15)
        if working:
            clock.session.report(1)
        clock.now = 8
        if working:
            assert not clock.session.done.wait(0.15)
            with clock.session.lock:
                clock.session.screen = page.result_screen(ready, "updated")
        assert clock.session.done.wait(1)
        assert calls == [2, 4, 6, 8]


def test_bar_and_guidance(ready):  # noqa: F811
    s = ready
    info = dict(number=1, says=["Read this"])
    assert ">Back<" not in page.render(page.offer(info))
    assert ">Back<" in page.render(page.offer(info, True))
    assert "Switch the device off and on again." in page.render(page.broken(s))
    assert switch.update(s) == "updated"
    body = page.render(page.broken(s))
    assert ">Back<" not in body
    assert "Tap Go back. You get the version from before, and your progress stays." in body
    note = dict(missing=["Lesson four"])
    body = page.render(page.choices(s, note, interrupted=True))
    assert ">Back<" not in body
    assert body.index("The version from before doesn&#x27;t show:") < body.index("Lesson four")
    assert ">Back<" in page.render(page.choices(s, note, menu=True))


def test_date_and_failures():
    now = page.datetime.now().year
    assert page.date(page.datetime(now, 1, 1).timestamp()) == "1 January"
    assert page.date(page.datetime(2001, 1, 1).timestamp()) == "1 Jan 2001"
    for result in ("failed", "invalid", None):
        assert page.result_screen(None, result).stay


def test_environment(device, monkeypatch):  # noqa: F811
    args = []
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-1")
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/example")
    monkeypatch.setattr(page.subprocess, "run", lambda cmd, **kw: args.extend(cmd))
    page.launch(device, "url")
    assert "--setenv=WAYLAND_DISPLAY=wayland-1" in args
    assert "--setenv=XDG_RUNTIME_DIR=/run/example" in args


def test_menu_broken_has_back(ready, monkeypatch):  # noqa: F811
    assert switch.update(ready) == "updated"
    monkeypatch.setattr(switch, "back", lambda *args: "broken")
    with desktop(ready, monkeypatch, True) as (send, _):
        send("back")
        assert ">Back<" in finish(send)
        assert "Last checked" in send("menu")


def test_menu_after_failed_switch(ready, monkeypatch):  # noqa: F811
    s = ready
    assert switch.update(s) == "updated"
    publish(s, 2)
    look(s, 80000)
    # Only the trial answers. The return consumes the waiting version.
    monkeypatch.setattr(switch, "answers", lambda store, *args: switch.trial(store).exists())
    with desktop(s, monkeypatch, True) as (send, _):
        send("review")
        send("yes")
        assert "Go back" in finish(send)
        assert "waiting" not in s.state()
        menu = send("menu")
        assert "No update is waiting." in menu and "See update" not in menu
        send("review", status=404)


def test_menu_after_interrupted_return(ready, monkeypatch):  # noqa: F811
    s = ready
    assert switch.update(s) == "updated"
    publish(s, 2)
    look(s, 80000)
    assert switch.update(s) == "updated"
    publish(s, 3)
    look(s, 160000)
    s.save(dict(s.state(), interrupted={"kind": "back", "to": s.version}))
    monkeypatch.setattr(switch, "answers", lambda *args: False)
    with desktop(s, monkeypatch, True) as (send, _):
        assert "Going back was interrupted" in send()
        send("today")
        assert "Go back" in finish(send)
        assert "Version 3 is ready." in send("menu")
        assert "Version 3" in send("review")


@pytest.mark.parametrize("action", ["today", "older"])
def test_interrupted_update_return(ready, monkeypatch, action):  # noqa: F811
    s = ready
    assert switch.update(s) == "updated"
    assert s.state()["previous"] is None
    publish(s, 2)
    look(s, 80000)
    mode = s.first.parent / "mode"
    mode.write_text("fail-real")
    copy = switch.copy

    def interrupt(source, dest, marker=None):
        if marker:
            monkeypatch.setattr(switch, "copy", copy)
            mode.write_text("")
            raise OSError("full")
        copy(source, dest, marker)

    monkeypatch.setattr(switch, "copy", interrupt)
    with desktop(s, monkeypatch, True) as (send, _):
        send("review")
        send("yes")
        assert "Going back was interrupted" in finish(send)
        send(action)
        assert "Start" in finish(send)
        assert s.current() == s.version
        assert (s.versions / s.version).is_dir()
        expected = "mine" if action == "older" else "changed by migration"
        assert (s.first / "data/save").read_text() == expected


@pytest.mark.parametrize("waiting", [False, True])
def test_interrupted_menu(ready, monkeypatch, waiting):  # noqa: F811
    s = ready
    assert switch.update(s) == "updated"
    if waiting:
        publish(s, 2)
        look(s, 80000)
    s.save(dict(s.state(), interrupted={"kind": "back", "to": None}, missing=[]))
    with desktop(s, monkeypatch, True) as (send, _):
        assert "Going back was interrupted" in send()
        menu = send("menu")
        assert "Finish going back first." in menu
        assert "Go back" in menu and "See update" not in menu
        assert "Version 2" not in menu and "No update is waiting." not in menu
        send("review", status=404)
        send("back")
        body = finish(send)
        assert "Going back was interrupted" in body
        assert "Today&#x27;s progress" in body and "Progress of" in body
        assert s.current() == s.version


@pytest.mark.parametrize("problem", [None, "no room"])
def test_interrupted_hides_waiting_problem(ready, problem):  # noqa: F811
    note = dict(ready.state(), interrupted={"kind": "back", "to": None}, problem=problem)
    screen = page.menu_screen(ready, note, None)
    assert screen.lines[2:] == ("Finish going back first.",)
    assert screen.buttons == (page.BACK,)


def test_change_when_note_read_fails(ready, monkeypatch):  # noqa: F811
    session = page.Session(ready, False, switch.at_start(ready))
    session.screen = page.working(1)

    def unreadable():
        raise OSError("cannot read note")

    def refuse(s, report):
        monkeypatch.setattr(s, "state", unreadable)
        return "low"

    monkeypatch.setattr(switch, "update", refuse)
    session.change("yes")
    assert session.screen == page.result_screen(ready, "low")
