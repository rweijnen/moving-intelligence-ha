"""Tests for the SockJS transport under the STOMP client.

The MI live endpoint is SockJS, not a raw WebSocket: connecting to
/app/websocket is answered with HTTP 400, and frames are wrapped in a SockJS
envelope. These tests pin both halves of that.
"""
from __future__ import annotations

import asyncio
import json
import re

import aiohttp

from conftest import stomp


# --- Envelope encoding / decoding --------------------------------------------


def test_outgoing_frame_is_wrapped_in_a_json_array():
    frame = "CONNECT\naccept-version:1.2\n\n\x00"
    encoded = stomp._encode_sockjs(frame)

    assert json.loads(encoded) == [frame]
    assert encoded.startswith("[") and encoded.endswith("]")


def test_message_envelope_can_carry_several_frames():
    kind, payloads = stomp._decode_sockjs(json.dumps(["A\x00", "B\x00"]).join(("a", "")))

    assert kind == stomp.SOCKJS_MESSAGE
    assert payloads == ["A\x00", "B\x00"]


def test_open_and_heartbeat_envelopes_carry_no_payload():
    assert stomp._decode_sockjs("o") == (stomp.SOCKJS_OPEN, [])
    assert stomp._decode_sockjs("h") == (stomp.SOCKJS_HEARTBEAT, [])


def test_close_envelope_is_classified_with_its_reason():
    kind, payloads = stomp._decode_sockjs('c[3000,"Go away!"]')

    assert kind == stomp.SOCKJS_CLOSE
    assert payloads == ["3000", "Go away!"]


def test_unrecognised_and_malformed_envelopes_are_rejected():
    assert stomp._decode_sockjs("") == ("", [])
    assert stomp._decode_sockjs("x[1]") == ("", [])
    assert stomp._decode_sockjs("a[not json") == ("", [])
    assert stomp._decode_sockjs('a{"not":"a list"}') == ("", [])


# --- Connection URL ----------------------------------------------------------


def test_sockjs_url_has_the_server_and_session_path_segments():
    url = str(stomp._sockjs_url())

    assert re.fullmatch(
        r"wss://app\.movingintelligence\.com/app/\d{3}/[a-z0-9]{8}/websocket", url
    ), url


def test_each_connection_gets_a_fresh_session_id():
    # SockJS treats a session id as single-use, so a reconnect must not reuse it.
    urls = {str(stomp._sockjs_url()) for _ in range(20)}
    assert len(urls) > 1


def test_sockjs_url_carries_no_token():
    # The JSESSIONID cookie authenticates the session (cookie_needed: true).
    assert stomp._sockjs_url().query_string == ""


# --- Handshake ---------------------------------------------------------------


class _FakeMessage:
    type = aiohttp.WSMsgType.TEXT

    def __init__(self, data: str) -> None:
        self.data = data


class _FakeWS:
    closed = False

    def __init__(self, incoming: list[str]) -> None:
        self._incoming = list(incoming)
        self.sent: list[str] = []

    async def send_str(self, data: str) -> None:
        self.sent.append(data)

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self._incoming:
            raise StopAsyncIteration
        return _FakeMessage(self._incoming.pop(0))


class _WSConnectCM:
    def __init__(self, ws):
        self._ws = ws

    async def __aenter__(self):
        return self._ws

    async def __aexit__(self, *_exc):
        return False


class _FakeJar:
    def clear(self, predicate=None):
        return None

    def update_cookies(self, cookies, response_url=None):
        return None


class _FakeSession:
    closed = False
    cookie_jar = _FakeJar()

    def __init__(self, ws: _FakeWS) -> None:
        self._ws = ws
        self.url: str | None = None

    def ws_connect(self, url, **_kwargs):
        self.url = url
        return _WSConnectCM(self._ws)


def _run(client, incoming: list[str]) -> _FakeWS:
    ws = _FakeWS(incoming)
    client._http = _FakeSession(ws)
    asyncio.run(client._connect_and_listen())
    return ws


def _sent_frames(ws: _FakeWS) -> list[str]:
    """Unwrap everything the client sent, asserting each was enveloped."""
    frames = []
    for raw in ws.sent:
        payload = json.loads(raw)
        assert isinstance(payload, list)
        frames.extend(payload)
    return frames


def test_connect_is_sent_only_after_the_open_frame():
    client = stomp.MiStompClient("SID", on_message=lambda *_: None)

    # No 'o': the server never opened the session, so we must stay quiet.
    assert _sent_frames(_run(client, ["h"])) == []

    ws = _run(client, ["o"])
    frames = _sent_frames(ws)
    assert len(frames) == 1
    assert frames[0].startswith("CONNECT\n")


def test_subscriptions_are_enveloped_after_connected():
    client = stomp.MiStompClient("SID", on_message=lambda *_: None)
    client._subscriptions = {"/user/topic/positionEvent": "sub-0"}

    connected = json.dumps(["CONNECTED\nversion:1.2\n\n\x00"]).join(("a", ""))
    ws = _run(client, ["o", connected])

    frames = _sent_frames(ws)
    assert frames[0].startswith("CONNECT\n")
    assert "SUBSCRIBE\n" in frames[1]
    assert "destination:/user/topic/positionEvent" in frames[1]
    assert client.is_connected


def test_messages_in_one_envelope_are_each_dispatched():
    seen: list[tuple[str, dict]] = []
    client = stomp.MiStompClient(
        "SID", on_message=lambda dest, body: seen.append((dest, body))
    )

    def _message(destination: str, body: dict) -> str:
        return (
            f"MESSAGE\ndestination:{destination}\n\n{json.dumps(body)}\x00"
        )

    envelope = json.dumps(
        [_message("/user/topic/positionEvent", {"a": 1}), _message("/t", {"b": 2})]
    ).join(("a", ""))
    _run(client, ["o", envelope])

    assert seen == [("/user/topic/positionEvent", {"a": 1}), ("/t", {"b": 2})]


def test_server_close_ends_the_listen_loop():
    client = stomp.MiStompClient("SID", on_message=lambda *_: None)
    # The frame after the close envelope must not be processed.
    late = json.dumps(["MESSAGE\ndestination:/t\n\n{}\x00"]).join(("a", ""))
    seen: list = []
    client._on_message = lambda dest, body: seen.append(dest)

    _run(client, ["o", 'c[3000,"Go away!"]', late])

    assert seen == []


# --- STOMP frame parsing -----------------------------------------------------


def test_frames_with_an_empty_body_are_parsed():
    # CONNECTED carries no body. Stripping the blank line that separates
    # headers from body used to make it unparseable, so the client never
    # registered as connected and never re-subscribed.
    frame = stomp._decode_frame("CONNECTED\nversion:1.2\nuser-name:someone\n\n\x00")

    assert frame is not None
    assert frame.command == "CONNECTED"
    assert frame.headers["user-name"] == "someone"
    assert frame.body == ""


def test_frames_with_a_body_still_parse():
    frame = stomp._decode_frame('MESSAGE\ndestination:/t\n\n{"a": 1}\x00')

    assert frame.command == "MESSAGE"
    assert frame.headers["destination"] == "/t"
    assert json.loads(frame.body) == {"a": 1}


def test_stomp_heartbeats_are_ignored():
    assert stomp._decode_frame("\n") is None
    assert stomp._decode_frame("") is None
