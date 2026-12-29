"""Diagnostics support for NPMplus."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant

from .coordinator import NPMplusConfigEntry

TO_REDACT = {
    "access_lists",
    "auth_request_locations",
    "auth_request_upstream",
    CONF_PASSWORD,
    CONF_USERNAME,
    "certificate_domain_names",
    "description",
    "domain_names",
    "forward_domain_name",
    "forward_host",
    "host",
    "nginx_error",
    "primary_domain",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: NPMplusConfigEntry
) -> dict[str, Any]:
    coordinator = entry.runtime_data
    data = coordinator.data

    return {
        "entry": {
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": dict(entry.options),
        },
        "server_version": data.server_version,
        "summary": vars(data.summary),
        "next_certificate_expiration": data.next_certificate_expiration,
        "proxy_hosts": [
            async_redact_data(vars(host), TO_REDACT)
            for host in data.proxy_hosts.values()
        ],
        "streams": [
            async_redact_data(vars(stream), TO_REDACT)
            for stream in data.streams.values()
        ],
        "dead_hosts": [
            async_redact_data(vars(host), TO_REDACT)
            for host in data.dead_hosts.values()
        ],
        "redirection_hosts": [
            async_redact_data(vars(host), TO_REDACT)
            for host in data.redirection_hosts.values()
        ],
        "certificates_count": len(data.certificates),
        "access_lists_count": len(data.access_lists),
    }
