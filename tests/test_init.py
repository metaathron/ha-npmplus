"""Tests for setting up an entry and for its devices."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.npmplus.api import NPMplusApiError, NPMplusClient
from custom_components.npmplus.const import CONF_VERIFY_SSL, DOMAIN
from custom_components.npmplus.diagnostics import async_get_config_entry_diagnostics


@pytest.fixture
def entry(hass: HomeAssistant) -> MockConfigEntry:
    """A configured entry."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_HOST: "npm.local",
            CONF_PORT: 81,
            CONF_USERNAME: "me@example.com",
            CONF_PASSWORD: "secret",
            CONF_VERIFY_SSL: False,
        },
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
def client() -> AsyncMock:
    """An NPMplus with one host of every kind."""
    mock = AsyncMock(spec=NPMplusClient)
    host = {"id": 1, "enabled": 1, "domain_names": ["www.example.com"], "meta": {}}
    mock.async_get_proxy_hosts.return_value = [
        {**host, "forward_scheme": "http", "forward_host": "web", "forward_port": 80}
    ]
    mock.async_get_dead_hosts.return_value = [host]
    mock.async_get_redirection_hosts.return_value = [host]
    mock.async_get_streams.return_value = [
        {
            "id": 1,
            "enabled": 1,
            "incoming_port": 22,
            "forwarding_host": "web",
            "forwarding_port": 22,
        }
    ]
    mock.async_get_certificates.return_value = []
    mock.async_get_access_lists.return_value = []
    mock.async_get_status.return_value = {}
    mock.async_check_version = AsyncMock(return_value={})
    with patch("custom_components.npmplus.NPMplusClient", return_value=mock):
        yield mock


async def test_devices_are_linked_to_the_server(
    hass: HomeAssistant, entry: MockConfigEntry, client: AsyncMock
) -> None:
    """Every device is connected through the NPMplus server."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    by_name = {device.name: device for device in devices}
    server = by_name.pop("NPMplus")
    assert by_name.keys() == {
        "404 Hosts",
        "Redirection Hosts",
        "Streams",
        "www.example.com",
    }
    assert {device.via_device_id for device in by_name.values()} == {server.id}

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_unreachable_at_startup_retries_setup(
    hass: HomeAssistant, entry: MockConfigEntry, client: AsyncMock
) -> None:
    """Setup is retried when NPMplus does not answer."""
    client.async_get_proxy_hosts.side_effect = NPMplusApiError("down")
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_diagnostics_hide_domains(
    hass: HomeAssistant, entry: MockConfigEntry, client: AsyncMock
) -> None:
    """People attach diagnostics to public issues, so no domain may leak."""
    host = {
        "id": 1,
        "enabled": 1,
        "domain_names": ["www.private.test"],
        "certificate_id": 1,
        "forward_host": "app.private.test",
        "forward_domain_name": "new.private.test",
        "meta": {"nginx_online": False, "nginx_err": "www.private.test failed"},
    }
    client.async_get_proxy_hosts.return_value = [host]
    client.async_get_dead_hosts.return_value = [host]
    client.async_get_redirection_hosts.return_value = [host]
    client.async_get_streams.return_value = [
        {
            "id": 1,
            "enabled": 1,
            "incoming_port": 22,
            "forwarding_host": "ssh.private.test",
            "forwarding_port": 22,
            "meta": {"npmplus_description": "ssh.private.test"},
            "npmplus_description": "ssh.private.test",
        }
    ]
    client.async_get_certificates.return_value = [
        {
            "id": 1,
            "nice_name": "private.test",
            "domain_names": ["*.private.test"],
            "provider": "letsencrypt",
        }
    ]
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert len(diagnostics["proxy_hosts"]) == 1
    text = repr(diagnostics)
    for private in ("private.test", "npm.local", "me@example.com", "secret"):
        assert private not in text


@pytest.mark.parametrize("current", [True, False])
async def test_both_forms_of_the_api(
    hass: HomeAssistant, entry: MockConfigEntry, client: AsyncMock, current: bool
) -> None:
    """NPMplus renames the state of nginx and drops some settings."""
    host = {"id": 1, "enabled": True, "domain_names": ["www.example.com"]}
    if current:
        host["meta"] = {"nginx_online": False, "nginx_err": "broken"}
        host |= {"http2_support": True, "block_exploits": False, "access_list_id": 3}
    else:
        host |= {"npmplus_nginx_online": False, "npmplus_nginx_err": "broken"}
    client.async_get_proxy_hosts.return_value = [host]
    client.async_get_dead_hosts.return_value = [host]
    client.async_get_redirection_hosts.return_value = [host]
    stream = client.async_get_streams.return_value[0]
    stream["npmplus_description" if current else "npmplus_name"] = "MariaDB"
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    for kind in ("proxy", "error404", "redirect"):
        problem = hass.states.get(f"binary_sensor.{kind}_www_example_com_nginx_problem")
        assert problem.state == "on"
        assert problem.attributes["nginx_error"] == "broken"
    attributes = hass.states.get("switch.proxy_www_example_com_enabled").attributes
    assert attributes.get("http2_support") is (True if current else None)
    assert ("block_exploits" in attributes) is current
    assert attributes.get("access_list_id") == (3 if current else None)
    assert any("MariaDB" in state.name for state in hass.states.async_all("switch"))


@pytest.mark.parametrize(
    ("scheme", "target", "port", "expected"),
    [
        ("http", "web", 80, "http://web:80"),
        ("https", "up_1", None, "https://up_1"),
        ("path", "/data/www", None, "unknown"),
        ("empty", "", None, "unknown"),
    ],
)
async def test_local_url(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    client: AsyncMock,
    scheme: str,
    target: str,
    port: int | None,
    expected: str,
) -> None:
    """Not every host forwards to a server with a port."""
    client.async_get_proxy_hosts.return_value[0] |= {
        "forward_scheme": scheme,
        "forward_host": target,
        "forward_port": port,
    }
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.proxy_www_example_com_local_url").state == expected


@pytest.mark.parametrize(
    ("values", "state", "upstream", "locations"),
    [
        ({"npmplus_auth_request": "none"}, "none", None, {}),
        (
            {
                "npmplus_auth_request": "authelia",
                "npmplus_auth_request_upstream": "http://auth.private.test:9091",
                "locations": [
                    {"path": "/same", "npmplus_auth_request": "authelia"},
                    {"path": "/inherits", "npmplus_auth_request": "global"},
                    {"path": "/api", "npmplus_auth_request": "none"},
                    {"path": "/older"},
                    {
                        "path": "^/x",
                        "location_type": "~",
                        "npmplus_auth_request": "anubis",
                    },
                    {
                        "path": "/off",
                        "enabled": False,
                        "npmplus_auth_request": "none",
                    },
                    {
                        "path": "/off2",
                        "npmplus_enabled": False,
                        "npmplus_auth_request": "none",
                    },
                ],
            },
            "authelia",
            "http://auth.private.test:9091",
            {"/api": "none", "/older": "none", "~ ^/x": "anubis"},
        ),
    ],
)
async def test_auth_request(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    client: AsyncMock,
    values: dict,
    state: str,
    upstream: str | None,
    locations: dict[str, str],
) -> None:
    """The sensor also tells about locations that are protected differently."""
    client.async_get_proxy_hosts.return_value[0] |= values
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    sensor = hass.states.get("sensor.proxy_www_example_com_auth_request")
    assert sensor.state == state
    assert sensor.attributes["upstream"] == upstream
    assert sensor.attributes["differing_locations"] == locations

    text = repr(await async_get_config_entry_diagnostics(hass, entry))
    assert "private.test" not in text
    assert "/api" not in text


async def test_no_auth_request_without_support(
    hass: HomeAssistant, entry: MockConfigEntry, client: AsyncMock
) -> None:
    """Nothing is claimed about a server that does not report it."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.proxy_www_example_com_auth_request") is None


FULL = "2026-12-09-r1-a30a954-2.15.1"


@pytest.mark.parametrize(
    ("check", "state", "latest"),
    [
        ({"latest": "2026-12-19-r1", "update_available": True}, "on", "2026-12-19-r1"),
        (
            {"latest": "2026-12-09-r1", "update_available": False},
            "off",
            "2026-12-09-r1",
        ),
        # A development build is newer than the latest release.
        (
            {"latest": "2026-11-18-r1", "update_available": False},
            "off",
            "2026-12-09-r1",
        ),
        # GitHub did not answer.
        ({"latest": "unknown", "update_available": False}, "unknown", None),
        ({"latest": None, "update_available": False}, "unknown", None),
    ],
)
async def test_update(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    client: AsyncMock,
    check: dict,
    state: str,
    latest: str | None,
) -> None:
    """NPMplus compares its version with the latest release on its own."""
    client.async_get_status.return_value = {"version": FULL}
    client.async_check_version.return_value = {"current": FULL, **check}
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    update = hass.states.get("update.npmplus")
    assert update.state == state
    assert update.attributes["installed_version"] == "2026-12-09-r1"
    assert update.attributes["latest_version"] == latest


async def test_version_is_checked_only_sometimes(
    hass: HomeAssistant, entry: MockConfigEntry, client: AsyncMock
) -> None:
    """Every check can make NPMplus ask GitHub."""
    client.async_get_status.return_value = {"version": FULL}
    client.async_check_version.return_value = {
        "current": "another form",
        "latest": "2026-12-19-r1",
        "update_available": True,
    }
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await entry.runtime_data.async_refresh()
    assert client.async_check_version.await_count == 1

    # Unless NPMplus was just updated.
    new = "2026-12-19-r1-2587d0b-2.15.1"
    client.async_get_status.return_value = {"version": new}
    client.async_check_version.return_value = {
        "current": new,
        "latest": "2026-12-19-r1",
        "update_available": False,
    }
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert client.async_check_version.await_count == 2
    assert hass.states.get("update.npmplus").state == "off"

    with patch("custom_components.npmplus.coordinator.monotonic", return_value=1e12):
        await entry.runtime_data.async_refresh()
    assert client.async_check_version.await_count == 3


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (
            {
                "npmplus_access_list_type": "custom",
                "npmplus_access_list_ids": [2, 1],
                "access_list_id": 1,
            },
            ["private.test guests", "Home"],
        ),
        (
            {
                "npmplus_access_list_type": "custom",
                "access_lists": [{"id": 1, "name": "Home"}],
            },
            ["Home"],
        ),
        # The old setting can still be there, but it does not apply.
        ({"npmplus_access_list_type": "public", "access_list_id": 1}, []),
        ({"access_list_id": 1}, ["Home"]),
        ({"npmplus_access_list_type": "custom", "npmplus_access_list_ids": [9]}, ["9"]),
        ({}, []),
    ],
)
async def test_access_lists(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    client: AsyncMock,
    values: dict,
    expected: list[str],
) -> None:
    """Names say more than numbers. A host can have several access lists."""
    client.async_get_access_lists.return_value = [
        {"id": 1, "name": "Home"},
        {"id": 2, "name": "private.test guests"},
    ]
    client.async_get_proxy_hosts.return_value[0] |= values
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    switch = hass.states.get("switch.proxy_www_example_com_enabled")
    assert switch.attributes["access_lists"] == expected
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert "private.test" not in repr(diagnostics)
