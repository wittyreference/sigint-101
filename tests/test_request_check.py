# ABOUTME: Pins which requests the console answers: asked by address or localhost, by its own pages.
# ABOUTME: A refused request gets 403 with a plain sentence and has no effect, whatever its route.

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sigint101.app import create_app
from sigint101.kiosk import KioskExit

EXIT = "/api/kiosk/exit"


@pytest.fixture
def exits():
    """The calls that reached the exit handler: a stand-in, so no test closes a real kiosk."""
    return []


@pytest.fixture
def client(tmp_path, exits):
    def stand_in():
        exits.append("called")
        return KioskExit(flag=Path("none"), closed=(), reason="stand-in")

    with TestClient(create_app(data_dir=tmp_path / "data", kiosk_exit=stand_in)) as asked:
        yield asked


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
    assert "127.0.0.1" in reply.text


@pytest.mark.parametrize("host, origin", [
    ("127.0.0.1:8008", "http://127.0.0.1:8008"),
    ("localhost:8008", "http://localhost:8008"),
    ("127.0.0.1", "http://127.0.0.1"),
    ("[::1]:8008", "http://[::1]:8008"),
    ("127.0.0.1:8008", None),                       # curl and the device's own checks send none
])
def test_a_request_from_the_console_itself_acts(client, exits, host, origin):
    headers = {"Host": host} | ({"Origin": origin} if origin else {})
    assert client.post(EXIT, headers=headers).status_code != 403
    assert exits == ["called"]


@pytest.mark.parametrize("origin", [
    "https://course.example", "http://127.0.0.1:9000", "http://127.0.0.1", "http://localhost:8008",
    "http://127.0.0.1:8008.course.example", "null", "",
])
def test_a_page_from_elsewhere_changes_nothing(client, exits, origin):
    headers = {"Host": "127.0.0.1:8008", "Origin": origin}
    assert client.post(EXIT, headers=headers).status_code == 403
    assert client.get("/api/spectrum", headers=headers).status_code == 403
    assert exits == []
