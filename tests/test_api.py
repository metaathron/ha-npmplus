"""Tests for the NPMplus API client (login, cookies, re-login on 401)."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from http.cookies import SimpleCookie
from typing import Any

import pytest

from custom_components.npmplus.api import (
    NPMplusApiError,
    NPMplusAuthError,
    NPMplusClient,
    NPMplusConnectionError,
    parse_datetime,
)


def _future() -> str:
    return (datetime.now(UTC) + timedelta(hours=1)).isoformat()


class FakeResponse:
    """Minimal stand-in for aiohttp.ClientResponse."""

    def __init__(
        self,
        status: int = 200,
        body: Any = None,
        cookies: dict[str, str] | None = None,
    ) -> None:
        self.status = status
        self._body = body
        self.content_type = "application/json" if body is not None else "text/plain"
        self.cookies: SimpleCookie = SimpleCookie()
        for name, value in (cookies or {}).items():
            self.cookies[name] = value

    async def json(self, content_type: str | None = "") -> Any:
        return self._body

    async def text(self) -> str:
        return str(self._body)

    async def __aenter__(self) -> FakeResponse:
        await asyncio.sleep(0)  # yield so concurrent requests interleave
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None


class FakeSession:
    """Fake aiohttp session driven by a handler(method, url, headers, json)."""

    def __init__(self, handler: Callable[..., FakeResponse]) -> None:
        self._handler = handler
        self.calls: list[tuple[str, str, dict[str, str]]] = []

    def request(self, method, url, *, json=None, headers=None, ssl=None):
        self.calls.append((method, url, dict(headers or {})))
        return self._handler(method, url, dict(headers or {}), json)

    def count(self, method: str, suffix: str) -> int:
        return sum(1 for m, u, _ in self.calls if m == method and u.endswith(suffix))


def _client(session: FakeSession) -> NPMplusClient:
    return NPMplusClient(
        host="npm.local",
        port=81,
        identity="admin@example.com",
        secret="secret",
        verify_ssl=False,
        session=session,  # type: ignore[arg-type]
    )


class FakeServer:
    """Issues numbered bearer tokens; only tokens in `valid` are accepted."""

    def __init__(self) -> None:
        self.issued = 0
        self.valid: set[str] = set()

    def invalidate_all(self) -> None:
        """Simulate an NPMplus restart that invalidates every session."""
        self.valid.clear()

    def __call__(self, method, url, headers, json):
        if url.endswith("/tokens"):
            self.issued += 1
            token = f"t{self.issued}"
            self.valid.add(token)
            return FakeResponse(200, {"token": token, "expires": _future()})
        auth = headers.get("Authorization", "")
        if auth.removeprefix("Bearer ") in self.valid:
            return FakeResponse(200, [{"id": 1}])
        return FakeResponse(401, {"error": {"message": "Unauthorized"}})


async def test_login_token_in_body() -> None:
    server = FakeServer()
    client = _client(FakeSession(server))
    await client.async_login()
    assert client.token.value == "t1"
    assert client.token.is_valid


async def test_login_auth_cookie_is_forwarded() -> None:
    def handler(method, url, headers, json):
        if url.endswith("/tokens"):
            return FakeResponse(
                200, {"expires": _future()}, cookies={"__Host-Http-token": "abc"}
            )
        assert headers.get("Cookie") == "__Host-Http-token=abc"
        return FakeResponse(200, [])

    session = FakeSession(handler)
    client = _client(session)
    assert await client.async_get_proxy_hosts() == []
    assert client.token.value is None
    assert client.token.cookie_header == "__Host-Http-token=abc"


async def test_login_without_token_or_cookie_fails() -> None:
    session = FakeSession(lambda *a: FakeResponse(200, {"expires": _future()}))
    with pytest.raises(NPMplusApiError, match="did not contain"):
        await _client(session).async_login()


async def test_login_http_400_is_auth_error() -> None:
    body = {"error": {"code": 400, "message": "Invalid email or password"}}
    session = FakeSession(lambda *a: FakeResponse(400, body))
    with pytest.raises(NPMplusAuthError, match="Invalid email or password"):
        await _client(session).async_login()


async def test_non_auth_http_error_is_api_error() -> None:
    def handler(method, url, headers, json):
        if url.endswith("/tokens"):
            return FakeResponse(200, {"token": "t", "expires": _future()})
        return FakeResponse(500, "boom")

    with pytest.raises(NPMplusApiError):
        await _client(FakeSession(handler)).async_get_streams()


async def test_relogin_after_server_rejects_valid_looking_token() -> None:
    """Regression: a 401 must trigger a *real* new login (PR #1)."""
    server = FakeServer()
    session = FakeSession(server)
    client = _client(session)

    await client.async_login()
    assert client.token.is_valid
    server.invalidate_all()  # e.g. NPMplus restarted, cookies/tokens void

    assert await client.async_get_proxy_hosts() == [{"id": 1}]
    assert session.count("POST", "/tokens") == 2
    assert client.token.value == "t2"


async def test_second_401_after_fresh_login_raises() -> None:
    def handler(method, url, headers, json):
        if url.endswith("/tokens"):
            return FakeResponse(200, {"token": "t", "expires": _future()})
        return FakeResponse(401, {})

    with pytest.raises(NPMplusAuthError):
        await _client(FakeSession(handler)).async_get_proxy_hosts()


async def test_concurrent_rejections_cause_a_single_relogin() -> None:
    server = FakeServer()
    session = FakeSession(server)
    client = _client(session)

    await client.async_login()
    server.invalidate_all()

    results = await asyncio.gather(
        client.async_get_proxy_hosts(),
        client.async_get_streams(),
        client.async_get_certificates(),
        client.async_get_dead_hosts(),
        client.async_get_redirection_hosts(),
        client.async_get_access_lists(),
    )
    assert all(r == [{"id": 1}] for r in results)
    # Initial login + exactly one re-login for all six rejected requests.
    assert session.count("POST", "/tokens") == 2


async def test_concurrent_first_requests_cause_a_single_login() -> None:
    server = FakeServer()
    session = FakeSession(server)
    client = _client(session)
    await asyncio.gather(*(client.async_get_streams() for _ in range(5)))
    assert session.count("POST", "/tokens") == 1


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        ("not a date", None),
        ({}, None),
        ("2030-01-02T03:04:05Z", datetime(2030, 1, 2, 3, 4, 5, tzinfo=UTC)),
        ("2030-01-02 03:04:05", datetime(2030, 1, 2, 3, 4, 5, tzinfo=UTC)),
        (0, datetime(1970, 1, 1, tzinfo=UTC)),
    ],
)
def test_parse_datetime(value: Any, expected: datetime | None) -> None:
    assert parse_datetime(value) == expected


async def test_renewal_may_take_minutes(monkeypatch: pytest.MonkeyPatch) -> None:
    """The certificate authority can be slow, other requests still time out."""
    monkeypatch.setattr("custom_components.npmplus.api.API_TIMEOUT", 0.02)

    class SlowResponse(FakeResponse):
        async def __aenter__(self) -> FakeResponse:
            await asyncio.sleep(0.05)
            return self

    def handler(method, url, headers, json):
        if url.endswith("/tokens"):
            return FakeResponse(200, {"token": "t", "expires": _future()})
        return SlowResponse(200, [])

    client = _client(FakeSession(handler))
    await client.async_renew_certificate(1)
    with pytest.raises(NPMplusConnectionError):
        await client.async_get_streams()
