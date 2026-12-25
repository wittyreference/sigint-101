# ABOUTME: Pins which requests the console answers: asked for by address or as localhost, sent by its own pages.
# ABOUTME: A refused request gets 403 with a plain sentence and has no effect, whatever route it names.

import pytest
from fastapi.testclient import TestClient

from sigint101.app import create_app

EXIT = "/api/kiosk/exit"


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(data_dir=tmp_path / "data")) as asked:
        yield asked


def _exits(tmp_path):
    log = tmp_path / "data" / "events.jsonl"
    return log.read_text(encoding="utf-8").count('"kiosk_exit"') if log.exists() else 0


@pytest.mark.parametrize("host", [
    "127.0.0.1:8008", "127.0.0.1", "localhost:8008", "LocalHost:8008", "[::1]:8008",
    "192.0.2.7:8160",                               # an address in a network
])
def test_the_console_answers_to_an_address_and_to_localhost(client, host):
    assert client.get("/", headers={"Host": host}).status_code == 200


@pytest.mark.parametrize("host", [
    "course.example:8008", "127.0.0.1.course.example:8008", "localhost.course.example",
    "course.example:127", "someone@127.0.0.1", "[::1", "",
])
@pytest.mark.parametrize("path", ["/", "/api/spectrum", "/static/app.css"])
def test_the_console_answers_to_no_other_name(client, host, path):
    reply = client.get(path, headers={"Host": host})
    assert reply.status_code == 403
    assert reply.headers["content-type"].startswith("text/plain")
    assert "http://127.0.0.1" in reply.text


@pytest.mark.parametrize("host, origin", [
    ("127.0.0.1:8008", "http://127.0.0.1:8008"),
    ("localhost:8008", "http://localhost:8008"),
    ("127.0.0.1", "http://127.0.0.1"),
    ("[::1]:8008", "http://[::1]:8008"),
    ("127.0.0.1:8008", None),                       # curl and the device's own checks send none
])
def test_the_consoles_own_pages_may_act(client, tmp_path, host, origin):
    headers = {"Host": host} | ({"Origin": origin} if origin else {})
    assert client.post(EXIT, headers=headers).status_code != 403
    assert _exits(tmp_path) == 1


@pytest.mark.parametrize("origin", [
    "https://course.example", "http://127.0.0.1:9000", "http://127.0.0.1", "http://localhost:8008",
    "http://127.0.0.1:8008.course.example", "null", "",
])
def test_a_page_from_elsewhere_changes_nothing(client, tmp_path, origin):
    headers = {"Host": "127.0.0.1:8008", "Origin": origin}
    assert client.post(EXIT, headers=headers).status_code == 403
    assert client.get("/api/spectrum", headers=headers).status_code == 403
    assert _exits(tmp_path) == 0
