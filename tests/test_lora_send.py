# ABOUTME: Exercises the rack Send route with a radio-interface double and real protobufs.
# ABOUTME: Pins send admission, radio readback, local routing outcomes, and event ordering.

import re
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from google.protobuf.json_format import MessageToDict
from meshtastic import tcp_interface
from meshtastic.protobuf import config_pb2, localonly_pb2, mesh_pb2, portnums_pb2
from pubsub import pub

from sigint101 import lora, safety
from sigint101.app import create_app
from sigint101.events import read_events
from sigint101.lora import LoRaListener, LoRaUnavailable

NODE = 123
SEND = "/api/lora/send"
LoRaConfig = config_pb2.Config.LoRaConfig
TCPInterface = tcp_interface.TCPInterface


class Radio:
    def __init__(self, lora=None, *, error=None, fast=None, nodes=None):
        self.myInfo = mesh_pb2.MyNodeInfo(my_node_num=NODE)
        self.localNode = SimpleNamespace(localConfig=localonly_pb2.LocalConfig())
        if lora is not None:
            self.localNode.localConfig.lora.CopyFrom(lora)
        self.isConnected = threading.Event()
        self.isConnected.set()
        self.error = error
        self.fast = fast
        self.nodes = nodes or {}
        self.calls = []
        self.closed = False

    def sendText(self, text, **kwargs):
        self.calls.append((text, kwargs))
        if self.error:
            raise self.error
        packet = mesh_pb2.MeshPacket(id=len(self.calls))
        if self.fast:
            self.routing(packet.id, self.fast)
        return packet

    def close(self):
        self.closed = True

    def routing(self, packet_id, reason="NONE", source=NODE):
        routing = mesh_pb2.Routing(error_reason=mesh_pb2.Routing.Error.Value(reason))
        decoded = MessageToDict(mesh_pb2.Routing.FromString(routing.SerializeToString()))
        packet = {"from": source, "rxSnr": 2.0, "decoded": {
            "portnum": "ROUTING_APP", "requestId": packet_id, "routing": decoded}}
        pub.sendMessage("meshtastic.receive", packet=packet, interface=self)


def console(tmp_path, connect):
    return TestClient(create_app(data_dir=tmp_path,
                                 lora_factory=lambda: LoRaListener(connect=connect)))


def rack_headers(client):
    page = client.get("/operate/lora").text
    nonce = re.search(r'data-lora-send-permit="([^"]+)"', page)
    assert nonce, "the rack has no Send control"
    assert page.count(safety.ANTENNA_NOTICE) == 1
    return {"X-LoRa-Send": nonce[1]}


def send_headers(page):
    return {"X-LoRa-Send": re.search(r'data-lora-send-permit="([^"]+)"', page)[1]}


def events(tmp_path):
    return [event for event in read_events(tmp_path / "events.jsonl")
            if event["kind"] in ("transmission", "transmission_outcome", "reception")]


def test_m28_try_can_send_one_fixed_test_with_the_antenna_notice(tmp_path):
    radio = Radio()
    with console(tmp_path, lambda *_: radio) as client:
        before = client.get("/lesson/28").text
        assert re.search(
            r'<section class="stage-panel[^"\n]*" data-stage="observe" hidden>', before
        )
        assert client.post("/api/predict?lesson_id=28", data={"prediction": "relayed"},
                           follow_redirects=False).status_code == 303
        page = client.get("/lesson/28").text
        stages = dict(re.findall(r'<section class="stage-panel[^"\n]*" data-stage="([^"]+)"'
                                r'[^>]*>(.*?)</section>', page, re.S))
        assert page.count('data-lora-send-permit=') == 1, "lesson 28 has no shared Send strip"
        assert page.count('data-lora-send>') == stages["try"].count('data-lora-send>') == 1
        strip = stages["try"].split('data-lora-send-permit=', 1)[1]
        assert stages["try"].count('data-safety-notice') == strip.count('data-safety-notice') == 1
        assert safety.ANTENNA_NOTICE in strip
        for stage in ("demo", "predict", "observe"):
            assert 'data-lora-send' not in stages[stage]
            assert safety.ANTENNA_NOTICE in stages[stage]
        assert 'data-lora-send' not in client.get("/lesson/11").text
        assert not radio.calls, "navigation and prediction must not send"

        permit = re.search(r'^"([^"]+)"', strip)[1]
        assert permit != rack_headers(client)["X-LoRa-Send"]
        result = client.post(SEND, headers={"X-LoRa-Send": permit})
        assert result.status_code == 200, result.text
        assert result.json()["send"]["status"] == "handed"
        assert client.post("/api/complete?lesson_id=28").json()["completed"] is True
        radio.routing(1)

    [(text, kwargs)] = radio.calls
    assert re.fullmatch(r"SIGINT 101 test [0-9a-f]{4}", text)
    assert kwargs == {"destinationId": "^all", "wantAck": True, "channelIndex": 0}
    logged = events(tmp_path)
    assert [event["kind"] for event in logged] == ["transmission", "transmission_outcome"]
    assert [event["payload"]["surface"] for event in logged] == ["lesson-28", "lesson-28"]
    assert logged[-1]["payload"]["status"] == "repeated"


@pytest.mark.parametrize("destination", [None, "all", "!fffffff", "!ffffffff", {"num": 124}])
def test_m28_refuses_invalid_destinations_without_falling_back_to_broadcast(tmp_path, destination):
    radio = Radio()
    with console(tmp_path, lambda *_: radio) as client:
        headers = send_headers(client.get("/lesson/28").text)
        result = client.post(SEND, headers=headers, json={"destination": destination})
        assert not radio.calls, "a non-broadcast request reached the SDK"
        assert result.status_code == 422
        reason = result.json()["reason"]
        assert "!1234abcd" in reason

    assert not events(tmp_path)
    refusals = [event["payload"] for event in read_events(tmp_path / "events.jsonl")
                if event["kind"] == "transmission_refused"]
    assert refusals == [{"surface": "lesson-28", "reason": reason}]


@pytest.mark.parametrize("destination", [
    None, "", "!fffffff", "0xzzzzzzzz", "!00000000", "0xffffffff", 0, 0xFFFFFFFF, True,
    {"num": 124},
])
def test_invalid_destination_is_rejected_before_opening_the_link(tmp_path, destination):
    attempts = []

    def absent(*args):
        attempts.append(args)
        raise OSError("connection refused")

    with console(tmp_path, absent) as client:
        result = client.post(SEND, headers=rack_headers(client), json={"destination": destination})
    assert result.status_code == 422, result.text
    assert not attempts


@pytest.mark.parametrize("path,surface", [("/operate/lora", "rack"), ("/lesson/28", "lesson-28")])
@pytest.mark.parametrize("destination,number", [("bench", 124), ("!0000007D", 125), (126, 126)])
def test_direct_send_uses_the_selected_node(tmp_path, path, surface, destination, number):
    config = LoRaConfig(region=LoRaConfig.US, tx_power=8, tx_enabled=True)
    radio = Radio(config, nodes={"bench": {"num": 124}})
    before = radio.localNode.localConfig.SerializeToString()
    with console(tmp_path, lambda *_: radio) as client:
        headers = send_headers(client.get(path).text)
        payload = {"destination": destination, "portNum": "ADMIN_APP", "tx_enabled": False}
        assert client.post(SEND, json=payload).status_code == 403
        assert not radio.calls
        response = client.post(SEND, headers=headers, json=payload)
        assert response.status_code == 200, response.text
        send = response.json()["send"]
        assert send["destination"] == number and send["surface"] == surface
        assert client.get("/api/lora").json()["nodes"] == ["bench"]
        radio.routing(1)
        assert client.get("/api/lora").json()["sends"][0]["status"] == "relayed"
        radio.routing(1, source=number)
        assert client.get("/api/lora").json()["sends"][0]["status"] == "acknowledged"
    assert radio.calls == [(send["text"], {
        "destinationId": number, "wantAck": True, "channelIndex": 0,
    })]
    assert radio.localNode.localConfig.SerializeToString() == before
    logged = events(tmp_path)
    assert [event["kind"] for event in logged] == [
        "transmission", "transmission_outcome", "transmission_outcome",
    ]
    assert [(event["payload"]["status"], event["payload"]["surface"],
             event["payload"]["destination"]) for event in logged] == [
        ("handed", surface, number), ("relayed", surface, number),
        ("acknowledged", surface, number),
    ]
    event_log = (tmp_path / "events.jsonl").read_text(encoding="utf-8")
    permit_logged = headers["X-LoRa-Send"] in event_log
    assert not permit_logged


@pytest.mark.parametrize("path", ["/operate/lora", "/lesson/28"])
def test_send_strip_displays_law_and_disclaimer(tmp_path, path):
    with console(tmp_path, lambda *_: Radio()) as client:
        page = client.get(path).text
    strip = page.split("data-lora-send-permit=", 1)[1]
    notice = re.search(r'<p[^>]*data-lora-legal[^>]*>(.*?)</p>', strip, re.S)
    assert notice and strip.count("data-lora-legal") == 1
    assert notice.start() < strip.index("data-lora-send>")
    words = " ".join(re.sub(r"<[^>]+>", "", notice[1].lower()).split())
    assert "low-power" in words and "902–928 mhz" in words and "part 15" in words
    assert "without a licence" in words and "amateur radio licence" in words
    assert "you are responsible for what you transmit" in words
    assert "authors accept no liability" in words
    limits = re.search(r"\b(?:beyond|outside|exceed\w*)\b[^.]*part 15[^.]*", words)
    assert limits and re.search(r"\b(?:needs?|requires?) a licen[cs]e\b", limits[0])
    assert re.search(r"module[’']s [^.]*\bpower\b[^.]*\bpresets?\b[^.]*\bbands?\b", limits[0])
    amateur_bands = r"amateur radio licen[cs]es?[^.]*\b(?:only amateur bands|amateur bands only)\b"
    assert re.search(amateur_bands, words)


@pytest.mark.parametrize("path", ["/operate/lora", "/lesson/28"])
def test_send_strip_links_to_part15_detail_and_back(tmp_path, path):
    with console(tmp_path, lambda *_: Radio()) as client:
        page = client.get(path).text
        law = client.get(f"/law?back={path}").text
    notice = re.search(r'<p[^>]*data-lora-legal[^>]*>(.*?)</p>', page, re.S)
    assert notice and f'href="/law?back={path}#part15-ism"' in notice[1]
    assert f'class="btn-back" href="{path}"' in law
    assert 'id="part15-ism"' in law


@pytest.mark.parametrize("path", ["/operate/lora", "/lesson/28"])
def test_send_is_enabled_with_legal_notice_shown(tmp_path, path):
    with console(tmp_path, lambda *_: Radio()) as client:
        page = client.get(path).text
    button = re.search(r'<button[^>]*data-lora-send[^>]*>Send</button>', page)
    assert button and "disabled" not in button[0]
    assert "data-lora-legal" in page


def test_send_rejects_client_supplied_surface(tmp_path):
    radio = Radio()
    with console(tmp_path, lambda *_: radio) as client:
        headers = rack_headers(client)
        assert client.post(SEND, headers=headers, json={"surface": "lesson-28"}).status_code == 422
        assert client.post(SEND, headers={"X-LoRa-Send": "invalid"}).status_code == 403
    assert not radio.calls and not events(tmp_path)


def test_rack_taps_send_exactly_one_fixed_broadcast_each(tmp_path):
    radio = Radio()
    with console(tmp_path, lambda *_: radio) as client:
        headers = rack_headers(client)
        assert client.post(SEND).status_code == 403
        assert 'data-lora-send-permit' not in client.get("/operate/ism").text
        for _ in range(25):
            result = client.post(SEND, json={"text": "overridden"}, headers=headers)
            assert result.status_code == 200, result.text
            assert result.json()["send"]["status"] == "handed"
        sends = client.get("/api/lora").json()["sends"]
    assert [row["packet_id"] for row in sends] == list(range(6, 26))
    assert len(radio.calls) == 25
    assert all(re.fullmatch(r"SIGINT 101 test [0-9a-f]{4}", text) for text, _ in radio.calls)
    assert all(kwargs == {"destinationId": "^all", "wantAck": True, "channelIndex": 0}
               for _, kwargs in radio.calls)
    logged = events(tmp_path)
    assert [event["kind"] for event in logged] == ["transmission"] * 25
    first = logged[0]["payload"]
    assert set(first) == {"packet_id", "text", "status", "reason", "channel", "destination",
                          "want_ack", "notice", "radio", "surface"}
    assert all(event["payload"]["surface"] == "rack" for event in logged)
    assert all(value is None for key, value in first["radio"].items() if key != "settings_read")
    assert first["radio"]["settings_read"] is False


def test_settings_report_only_read_fields_with_correct_units(tmp_path):
    radio = Radio(LoRaConfig(region=LoRaConfig.US, modem_preset=LoRaConfig.LONG_TURBO,
                             override_frequency=908.75, frequency_offset=0.125,
                             hop_limit=4, channel_num=14, tx_enabled=True))
    with console(tmp_path, lambda *_: radio) as client:
        sent = client.post(SEND, headers=rack_headers(client)).json()["send"]
        readback = client.get("/api/lora").json()["radio"]
    assert readback == sent["radio"] == events(tmp_path)[0]["payload"]["radio"]
    assert readback == {"settings_read": True, "local_node_num": NODE, "region": "US",
                        "preset": None, "use_preset": False, "hop_limit": 4, "tx_enabled": True,
                        "tx_power": 0, "channel_num": 14, "freq_hz": 908_750_000,
                        "override_frequency_mhz": 908.75, "frequency_offset_mhz": 0.125}


def test_radio_can_refuse_tx_only_after_settings_arrive(tmp_path):
    radio = Radio(LoRaConfig(tx_enabled=False, use_preset=True, modem_preset=LoRaConfig.LONG_TURBO))
    with console(tmp_path, lambda *_: radio) as client:
        response = client.post(SEND, headers=rack_headers(client))
        assert response.status_code == 409
        assert client.get("/api/lora").json()["radio"]["preset"] == "LONG_TURBO"
    assert not radio.calls and not events(tmp_path)


@pytest.mark.parametrize("reason,status", [
    ("NONE", "repeated"), ("MAX_RETRANSMIT", "no-repeat"), ("NO_CHANNEL", "error"),
])
def test_wire_outcome_matches_connection_request_and_local_node(tmp_path, reason, status):
    radio = Radio()
    with console(tmp_path, lambda *_: radio) as client:
        assert client.post(SEND, headers=rack_headers(client)).status_code == 200
        Radio().routing(1)
        radio.routing(2)
        radio.routing(1, source=NODE + 1)
        radio.myInfo = None
        radio.routing(1, source=None)
        assert client.get("/api/lora").json()["sends"][0]["status"] == "handed"
        radio.myInfo = mesh_pb2.MyNodeInfo(my_node_num=NODE)
        radio.routing(1, reason)
        radio.routing(1, "NO_ROUTE")
        assert client.get("/api/lora").json()["sends"][0]["status"] == status
    logged = events(tmp_path)
    assert [event["kind"] for event in logged] == [
        "transmission", "reception", "reception", "reception", "transmission_outcome"]
    assert logged[-1]["payload"] == {"packet_id": 1, "reason": reason, "status": status,
                                     "sender_node_num": NODE, "text": logged[0]["payload"]["text"],
                                     "surface": "rack", "destination": "^all"}


def test_fast_routing_reply_is_not_lost_before_send_returns(tmp_path):
    radio = Radio(fast="NO_CHANNEL")
    with console(tmp_path, lambda *_: radio) as client:
        send = client.post(SEND, headers=rack_headers(client)).json()["send"]
    assert (send["status"], send["reason"]) == ("error", "NO_CHANNEL")
    assert [event["kind"] for event in events(tmp_path)] == [
        "transmission", "transmission_outcome"]


def test_mid_send_socket_failure_returns_503_and_logs_lost(tmp_path):
    old, replacement = Radio(error=OSError("pipe closed")), Radio()
    radios = iter([old, replacement])
    with console(tmp_path, lambda *_: next(radios)) as client:
        response = client.post(SEND, headers=rack_headers(client))
        assert response.status_code == 503
        assert "pipe closed" in response.json()["reason"]
        assert response.json()["send"]["status"] == "lost"
        assert client.get("/api/lora").json()["sends"][0]["status"] == "lost"
    assert old.closed and not replacement.calls
    assert events(tmp_path)[0]["payload"]["status"] == "lost"


def test_send_starts_lazily_and_refuses_absent_daemon(tmp_path):
    def absent(*_):
        raise OSError("connection refused")

    with console(tmp_path, absent) as client:
        response = client.post(SEND, headers=rack_headers(client))
        assert response.status_code == 503
        assert "connection refused" in response.json()["reason"]
    assert not events(tmp_path)


def test_default_console_cannot_reach_a_radio_from_tests(tmp_path):
    with TestClient(create_app(data_dir=tmp_path)) as client:
        response = client.post(SEND, headers=rack_headers(client))
        assert response.status_code == 503
        assert "unavailable in tests" in response.json()["reason"]


def test_stop_waits_for_send_to_leave_the_interface(tmp_path):
    entered, release, stopping = threading.Event(), threading.Event(), threading.Event()

    class HeldRadio(Radio):
        def sendText(self, text, **kwargs):
            entered.set()
            assert release.wait(5)
            assert not self.closed
            return super().sendText(text, **kwargs)

    radio = HeldRadio(fast="NO_CHANNEL")
    with console(tmp_path, lambda *_: radio) as client, ThreadPoolExecutor(2) as workers:
        headers = rack_headers(client)
        sent = workers.submit(client.post, SEND, headers=headers)

        def stop():
            stopping.set()
            client.app.state.lora.stop()

        try:
            assert entered.wait(5)
            ended = workers.submit(stop)
            assert stopping.wait(5)
            with pytest.raises(TimeoutError):
                ended.result(timeout=0.05)
        finally:
            release.set()
        assert sent.result(timeout=5).status_code == 200
        ended.result(timeout=5)
    assert radio.closed


def test_outcome_logging_error_does_not_break_receiver(tmp_path):
    radio = Radio()
    with console(tmp_path, lambda *_: radio) as client:
        assert client.post(SEND, headers=rack_headers(client)).status_code == 200
        path = tmp_path / "events.jsonl"
        path.rename(tmp_path / "events.saved")
        path.mkdir()
        radio.routing(1)
        assert client.get("/api/lora").json()["sends"][0]["status"] == "repeated"


def test_direct_safety_caller_cannot_transmit():
    radio = Radio()
    with pytest.raises(PermissionError):
        safety.send_lora_text(radio, "SIGINT 101 test abcd")
    assert radio.calls == []


@pytest.mark.parametrize("text", ["", "é" * 117, "\ud800"])
def test_safety_validates_utf8_payload_size_before_accessing_radio(text):
    radio = Radio()
    with pytest.raises(ValueError):
        safety.send_lora_text(radio, text)
    assert radio.calls == []


def test_full_radio_queue_refuses_before_the_sdk_can_wait_on_a_lost_link(tmp_path):
    release = threading.Event()

    class FullQueueRadio(Radio):
        queueStatus = mesh_pb2.QueueStatus(free=0)

        def sendText(self, text, **kwargs):
            self.isConnected.clear()
            assert release.wait(5)
            return super().sendText(text, **kwargs)

    radio = FullQueueRadio()
    with console(tmp_path, lambda *_: radio) as client, ThreadPoolExecutor(1) as workers:
        sent = workers.submit(client.post, SEND, headers=rack_headers(client))
        try:
            response = sent.result(timeout=1)
            assert response.status_code == 503
            assert "queue is full" in response.json()["reason"]
        finally:
            release.set()
    assert not radio.calls and not events(tmp_path)


def test_send_does_not_hold_the_lifecycle_mutex_during_sdk_io(tmp_path):
    entered, release = threading.Event(), threading.Event()

    class HeldRadio(Radio):
        def sendText(self, text, **kwargs):
            entered.set()
            assert release.wait(5)
            return super().sendText(text, **kwargs)

    with console(tmp_path, lambda *_: HeldRadio()) as client, ThreadPoolExecutor(1) as workers:
        sent = workers.submit(client.post, SEND, headers=rack_headers(client))
        try:
            assert entered.wait(5)
            lock = client.app.state.lora._life
            assert lock.acquire(blocking=False)
            lock.release()
        finally:
            release.set()
        assert sent.result(timeout=5).status_code == 200


def test_sdk_reconnect_without_a_socket_cannot_report_a_handoff(tmp_path, monkeypatch):
    class Reconnecting(TCPInterface):
        def __init__(self, **kwargs):
            super().__init__(connectNow=False, **kwargs)
            self.isConnected.set()
            self.currentPacketId = 1
            self.myInfo = mesh_pb2.MyNodeInfo(my_node_num=NODE)

    monkeypatch.setattr(tcp_interface, "TCPInterface", Reconnecting)
    with TestClient(create_app(data_dir=tmp_path)) as client:
        response = client.post(SEND, headers=rack_headers(client))
        assert response.status_code == 503
        assert response.json()["send"]["status"] == "lost"
        assert response.json()["send"]["packet_id"] is None
    assert [event["payload"]["status"] for event in events(tmp_path)] == ["lost"]


def test_only_matched_routing_is_excluded_from_receptions(tmp_path):
    class RoutingRadio(Radio):
        def sendText(self, text, **kwargs):
            self.routing(99, "NO_CHANNEL")
            return super().sendText(text, **kwargs)

    radio = RoutingRadio(fast="NO_CHANNEL")
    with console(tmp_path, lambda *_: radio) as client:
        assert client.post(SEND, headers=rack_headers(client)).status_code == 200
        radio.routing(1, "NO_ROUTE")
        radio.routing(98)
        radio.routing(1, source=NODE + 1)
        assert len(client.get("/api/lora").json()["packets"]) == 3
    assert [event["kind"] for event in events(tmp_path)].count("reception") == 3


@pytest.mark.parametrize("failure", [None, "partial", "backpressure", "without protocol"])
def test_sdk_handoff_requires_one_complete_frame(tmp_path, monkeypatch, failure):
    frames = []

    class Wire:
        def send(self, frame, _flags):
            if failure == "backpressure":
                raise BlockingIOError("the socket would block")
            frames.append(frame)
            return 1 if failure == "partial" else len(frame)

        def shutdown(self, _how):
            pass

        def close(self):
            pass

    class Connected(TCPInterface):
        def __init__(self, **kwargs):
            super().__init__(connectNow=False, noProto=failure == "without protocol", **kwargs)
            self.isConnected.set()
            self.currentPacketId = 1
            self.myInfo = mesh_pb2.MyNodeInfo(my_node_num=NODE)
            self.socket = Wire()

        def myConnect(self):
            pytest.fail("a radio test cannot dial the network")

    monkeypatch.setattr(tcp_interface, "TCPInterface", Connected)
    with TestClient(create_app(data_dir=tmp_path)) as client:
        result = client.post(SEND, headers=rack_headers(client))
        assert result.status_code == (503 if failure else 200)
        record = result.json()["send"]
    assert len(frames) == (0 if failure in ("backpressure", "without protocol") else 1)
    assert record["status"] == ("lost" if failure else "handed")
    if failure == "backpressure":
        assert record["reason"] == "the socket would block"
    if not failure:
        frame = frames[0]
        assert int.from_bytes(frame[2:4], "big") == len(frame) - 4
        packet = mesh_pb2.ToRadio.FromString(frame[4:]).packet
        assert packet.id == record["packet_id"] and packet.want_ack
        assert packet.decoded.payload.decode() == record["text"]


def test_a_send_permit_cannot_write_a_mesh_control_packet(tmp_path, monkeypatch):
    frames = []

    class ControlRadio(TCPInterface):
        def __init__(self, **kwargs):
            super().__init__(connectNow=False, **kwargs)
            self.isConnected.set()
            self.currentPacketId = 1
            self.myInfo = mesh_pb2.MyNodeInfo(my_node_num=NODE)

        def _sendToRadioImpl(self, frame):
            frames.append(frame)

        def sendText(self, *_args, **_kwargs):
            frame = mesh_pb2.ToRadio()
            frame.packet.to = 124
            frame.packet.decoded.portnum = portnums_pb2.ADMIN_APP
            self._sendToRadio(frame)
            return frame.packet

    monkeypatch.setattr(tcp_interface, "TCPInterface", ControlRadio)
    with TestClient(create_app(data_dir=tmp_path)) as client:
        response = client.post(SEND, headers=rack_headers(client))
    assert not frames, "a mesh control packet reached the wire"
    assert response.status_code == 403
    assert "text" in response.json()["reason"].lower()


def test_start_and_stop_have_a_bounded_admission_wait(tmp_path, monkeypatch):
    monkeypatch.setattr(lora, "OPERATION_WAIT_S", 0.01, raising=False)
    entered, release = threading.Event(), threading.Event()

    class HeldRadio(Radio):
        def sendText(self, text, **kwargs):
            entered.set()
            assert release.wait(5)
            return super().sendText(text, **kwargs)

    with console(tmp_path, lambda *_: HeldRadio()) as client, ThreadPoolExecutor(3) as workers:
        send = workers.submit(client.post, SEND, headers=rack_headers(client))
        try:
            assert entered.wait(5)
            listener = client.app.state.lora
            attempts = [workers.submit(method) for method in (listener.start, listener.stop)]
            for attempt in attempts:
                with pytest.raises(LoRaUnavailable, match="busy"):
                    attempt.result(timeout=1)
        finally:
            release.set()
        assert send.result(timeout=5).status_code == 200


def test_queue_filling_during_sdk_call_cannot_defer_a_write(tmp_path, monkeypatch):
    class FilledBeforeWrite(TCPInterface):
        def __init__(self, **kwargs):
            super().__init__(connectNow=False, **kwargs)
            self.isConnected.set()
            self.currentPacketId = 1
            self.myInfo = mesh_pb2.MyNodeInfo(my_node_num=NODE)
            self.queueStatus = mesh_pb2.QueueStatus(free=1)

        def sendText(self, *args, **kwargs):
            self.queueStatus.free = 0
            return super().sendText(*args, **kwargs)

        def _queueHasFreeSpace(self):
            pytest.fail("the SDK must never poll for queue capacity")

    monkeypatch.setattr(tcp_interface, "TCPInterface", FilledBeforeWrite)
    with TestClient(create_app(data_dir=tmp_path)) as client:
        response = client.post(SEND, headers=rack_headers(client))
        assert response.status_code == 503
        assert "queue is full" in response.json()["reason"]
    assert not events(tmp_path)
