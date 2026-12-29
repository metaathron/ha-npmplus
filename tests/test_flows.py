"""Tests of the flows and of updates against a simulated NPMplus.

The answers follow the source code of NPMplus: wrong credentials are refused
with 403, an invalid session with 401, and a login of an account with
two-factor authentication succeeds without giving access to anything.
"""

from __future__ import annotations

from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import aiohttp
from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_USER, ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.npmplus.api import async_create_session
from custom_components.npmplus.const import CONF_VERIFY_SSL, DOMAIN

from .test_api import FakeResponse, FakeSession

DATA = {
    CONF_HOST: "npm.local",
    CONF_PORT: 81,
    CONF_USERNAME: "me@example.com",
    CONF_PASSWORD: "good",
    CONF_VERIFY_SSL: False,
}


def _host(host_id: int, domain: str) -> dict[str, Any]:
    return {"id": host_id, "enabled": 1, "domain_names": [domain], "meta": {}}


class Server:
    """An NPMplus with one user."""

    def __init__(self) -> None:
        self.password = "good"
        self.two_factor = False
        self.public_version = True
        self.forbidden: set[str] = set()
        self.login_status: int | None = None
        self.answers: dict[str, Any] = {
            "/nginx/proxy-hosts": [_host(1, "www.example.com")],
            "/nginx/dead-hosts": [_host(1, "old.example.com")],
        }

    def __call__(self, method, url, headers, json) -> FakeResponse:
        path = url.split("/api", 1)[1]
        if path == "/tokens":
            if self.login_status:
                return FakeResponse(self.login_status, {"error": {"message": "no"}})
            if json["secret"] != self.password:
                body = {"error": {"message": "Invalid email or password"}}
                return FakeResponse(403, body)
            expires = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
            if self.two_factor:
                return FakeResponse(
                    200,
                    {"requiresTotp": True, "expires": expires},
                    cookies={"__Host-Http-challenge_token": "challenge"},
                )
            return FakeResponse(
                200, {"expires": expires}, cookies={"__Host-Http-token": self.password}
            )
        if path == "/":
            return FakeResponse(200, {"version": "1"} if self.public_version else {})
        if headers.get("Cookie") != f"__Host-Http-token={self.password}":
            return FakeResponse(401, {"error": {"message": "Invalid or expired token"}})
        if path in self.forbidden:
            return FakeResponse(403, {"error": {"message": "Permission Denied"}})
        answer = self.answers.get(path, [])
        return FakeResponse(200, answer)


@pytest.fixture
def server() -> Server:
    return Server()


@pytest.fixture
def session(server: Server) -> Generator[FakeSession]:
    """Connect the integration to the simulated server."""
    session = FakeSession(server)
    with (
        patch("custom_components.npmplus.async_create_session", return_value=session),
        patch(
            "custom_components.npmplus.config_flow.async_create_session",
            return_value=session,
        ),
    ):
        yield session


async def _setup(hass: HomeAssistant, **data: Any) -> MockConfigEntry:
    data = {**DATA, **data}
    entry = MockConfigEntry(
        domain=DOMAIN, data=data, unique_id=f"{data[CONF_HOST]}:{data[CONF_PORT]}"
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _add(hass: HomeAssistant, **data: Any) -> dict[str, Any]:
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    return await flow.async_configure(result["flow_id"], {**DATA, **data})


async def test_add(hass: HomeAssistant, session: FakeSession) -> None:
    result = await _add(hass)
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].state is ConfigEntryState.LOADED


@pytest.mark.parametrize(
    ("attribute", "value", "error"),
    [
        ("password", "other", "invalid_auth"),
        ("two_factor", True, "two_factor"),
        ("forbidden", {"/nginx/streams"}, "no_permission"),
        ("login_status", 429, "too_many_attempts"),
        ("login_status", 500, "cannot_connect"),
        ("answers", {"/nginx/proxy-hosts": "<html>"}, "cannot_connect"),
    ],
)
async def test_problems_are_explained_when_adding(
    hass: HomeAssistant,
    session: FakeSession,
    server: Server,
    attribute: str,
    value: Any,
    error: str,
) -> None:
    """Nothing is added that would fail right after."""
    setattr(server, attribute, value)
    result = await _add(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}


async def test_missing_permission_is_not_a_wrong_password(
    hass: HomeAssistant, session: FakeSession, server: Server
) -> None:
    server.forbidden = {"/nginx/access-lists"}
    entry = await _setup(hass)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert not hass.config_entries.flow.async_progress()


async def test_wrong_password_does_not_hammer_the_server(
    hass: HomeAssistant, session: FakeSession, server: Server, freezer: Any
) -> None:
    """NPMplus blocks logins after five failures, also those of the user."""
    entry = await _setup(hass)
    server.password = "changed"
    before = session.count("POST", "/tokens")
    for _ in range(5):
        freezer.tick(60)
        await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert session.count("POST", "/tokens") - before == 1
    (flow,) = hass.config_entries.flow.async_progress()
    assert flow["context"]["source"] == SOURCE_REAUTH

    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_USERNAME: "me@example.com", CONF_PASSWORD: "changed"}
    )
    await hass.async_block_till_done()
    assert result["reason"] == "reauth_successful"
    assert entry.state is ConfigEntryState.LOADED


@pytest.mark.parametrize("answer", ["<html>maintenance</html>", {}, None])
async def test_unexpected_answer_does_not_delete_devices(
    hass: HomeAssistant, session: FakeSession, server: Server, answer: Any
) -> None:
    """A maintenance page is not an NPMplus without hosts."""
    entry = await _setup(hass)
    server.answers["/nginx/proxy-hosts"] = answer
    await entry.runtime_data.async_refresh()
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert not entry.runtime_data.last_update_success
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert "www.example.com" in {device.name for device in devices}


async def test_host_that_returns_gets_its_entities_back(
    hass: HomeAssistant, session: FakeSession, server: Server
) -> None:
    """For example after restoring a backup of NPMplus."""
    entry = await _setup(hass)
    hosts = server.answers["/nginx/proxy-hosts"]
    for answer in ([], hosts):
        server.answers["/nginx/proxy-hosts"] = answer
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        state = hass.states.get("switch.proxy_www_example_com_enabled")
        assert (state is not None) is bool(answer)


async def test_name_follows_the_domain(
    hass: HomeAssistant, session: FakeSession, server: Server
) -> None:
    entry = await _setup(hass)
    server.answers["/nginx/dead-hosts"] = [_host(1, "new.example.com")]
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    state = hass.states.get("switch.error404_old_example_com_enabled")
    assert state.name == "404 Hosts new.example.com enabled"


async def test_reconfigure_follows_a_moved_server(
    hass: HomeAssistant, session: FakeSession, caplog: pytest.LogCaptureFixture
) -> None:
    """The old address becomes free, the new one cannot be added twice."""
    entry = await _setup(hass)
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**DATA, CONF_HOST: "new.local"}
    )
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_HOST] == "new.local"
    assert "update listener" not in caplog.text

    assert (await _add(hass, host="new.local"))["reason"] == "already_configured"
    assert (await _add(hass))["type"] is FlowResultType.CREATE_ENTRY

    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], DATA)
    assert result["reason"] == "already_configured"


async def test_options_apply_immediately(
    hass: HomeAssistant, session: FakeSession
) -> None:
    entry = await _setup(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(
        result["flow_id"], {"scan_interval": 77}
    )
    await hass.async_block_till_done()
    assert entry.runtime_data.update_interval == timedelta(seconds=77)


async def test_session_stores_no_cookies(hass: HomeAssistant) -> None:
    """The login must not be sent to other services on the same hostname."""
    assert isinstance(
        async_create_session(hass, True).cookie_jar, aiohttp.DummyCookieJar
    )


@pytest.mark.parametrize("public", [True, False])
async def test_server_version(
    hass: HomeAssistant, server: Server, session: FakeSession, public: bool
) -> None:
    """The next NPMplus tells the version only after a login."""
    server.public_version = public
    server.answers["/version/check"] = {"current": "1", "latest": "2"}
    await _setup(hass)
    assert hass.states.get("sensor.npmplus_server_version").state == "1"


async def test_missing_version_breaks_nothing(
    hass: HomeAssistant, server: Server, session: FakeSession
) -> None:
    """The version is only for information."""
    server.public_version = False
    server.forbidden = {"/version/check"}
    entry = await _setup(hass)
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get("sensor.npmplus_server_version").state == "unknown"
