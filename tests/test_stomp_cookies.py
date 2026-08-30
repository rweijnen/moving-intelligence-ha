"""Regression tests for the STOMP WebSocket cookie handling.

Guards against passing `cookies=` to aiohttp's ws_connect(), which raises
"ClientSession.ws_connect() got an unexpected keyword argument 'cookies'"
and made the live connection fail on every reconnect attempt.
"""
from __future__ import annotations

import asyncio
import inspect

import aiohttp

from conftest import stomp


def test_aiohttp_ws_connect_has_no_cookies_kwarg():
    """The premise of the fix: ws_connect() never accepted `cookies`."""
    params = inspect.signature(aiohttp.ClientSession.ws_connect).parameters
    assert "cookies" not in params


class _FakeWS:
    closed = False

    async def send_str(self, _data):
        return None

    def __aiter__(self):
        return self

    async def __anext__(self):
        raise StopAsyncIteration


class _WSConnectCM:
    def __init__(self, ws):
        self._ws = ws

    async def __aenter__(self):
        return self._ws

    async def __aexit__(self, *_exc):
        return False


class _FakeJar:
    def __init__(self):
        self.cookies: dict[str, str] = {}
        self.calls: list[str] = []

    def clear(self, predicate=None):
        self.calls.append("clear")
        self.cookies.clear()

    def update_cookies(self, cookies, response_url=None):
        self.calls.append("update")
        self.response_url = response_url
        self.cookies.update(cookies)


class _FakeSession:
    closed = False

    def __init__(self):
        self.cookie_jar = _FakeJar()
        self.ws_connect_kwargs: dict | None = None

    def ws_connect(self, url, **kwargs):
        # Mirror real aiohttp: unknown kwargs are a TypeError.
        if "cookies" in kwargs:
            raise TypeError(
                "ClientSession.ws_connect() got an unexpected keyword argument 'cookies'"
            )
        self.ws_connect_kwargs = kwargs
        return _WSConnectCM(_FakeWS())


def _connect_once(client, session):
    client._http = session
    asyncio.run(client._connect_and_listen())


def test_session_id_goes_on_the_cookie_jar_not_ws_connect():
    client = stomp.MiStompClient("SESSION-1", on_message=lambda *_: None)
    session = _FakeSession()

    _connect_once(client, session)

    assert "cookies" not in session.ws_connect_kwargs
    assert session.cookie_jar.cookies == {"JSESSIONID": "SESSION-1"}
    assert str(session.cookie_jar.response_url) == stomp.SESSION_API_BASE


def test_stale_session_id_does_not_survive_reconnect():
    client = stomp.MiStompClient("SESSION-1", on_message=lambda *_: None)
    session = _FakeSession()

    _connect_once(client, session)
    client.update_session_id("SESSION-2")
    _connect_once(client, session)

    assert session.cookie_jar.cookies == {"JSESSIONID": "SESSION-2"}
    # Jar is cleared before each connect so a previous id cannot linger.
    assert session.cookie_jar.calls == ["clear", "update", "clear", "update"]
