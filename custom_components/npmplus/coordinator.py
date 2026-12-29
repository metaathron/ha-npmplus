"""DataUpdateCoordinator for the NPMplus integration."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime
import logging
import re
from time import monotonic

from homeassistant.config_entries import ConfigEntry, ConfigEntryAuthFailed
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import NPMplusApiError, NPMplusAuthError, NPMplusClient
from .api import parse_datetime as _parse_dt
from .const import (
    CERT_EXPIRY_CRITICAL_DAYS,
    CERT_EXPIRY_WARNING_DAYS,
    DOMAIN,
    VERSION_CHECK_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)


@dataclass
class CertificateData:
    """A single NPMplus certificate."""

    id: int
    nice_name: str
    domain_names: list[str]
    provider: str
    expires_on: datetime | None

    @property
    def is_renewable(self) -> bool:
        """Only ACME (Let's Encrypt) certificates can be force-renewed via the API.

        Custom/uploaded certificates (provider "other") have no ACME account
        behind them, so the renew endpoint has nothing to renew.
        """
        # The first name is from NPMplus up to 2026-12-19.
        return self.provider in ("letsencrypt", "acme")


@dataclass
class AccessListData:
    """A single NPMplus access list."""

    id: int
    name: str
    satisfy_any: bool
    items_count: int


def _meta_fields(item: dict) -> tuple[bool | None, str | None]:
    """Extract the (nginx_online, nginx_err) diagnostic fields NPMplus attaches to hosts."""
    if "npmplus_nginx_online" in item:
        return item["npmplus_nginx_online"], item.get("npmplus_nginx_err") or None
    # NPMplus up to 2026-12-19 keeps them here.
    meta = item.get("meta") or {}
    return meta.get("nginx_online"), meta.get("nginx_err")


def _optional_flag(item: dict, key: str) -> bool | None:
    """Return a setting, or None if this version of NPMplus does not have it."""
    return bool(item[key]) if key in item else None


def _access_list_names(item: dict, names: dict[int, str]) -> list[str]:
    """Return the access lists of a host in all forms the API has had."""
    if item.get("npmplus_access_list_type", "custom") != "custom":
        return []
    if "access_lists" in item:
        ids = [access_list["id"] for access_list in item["access_lists"] or []]
    elif "npmplus_access_list_ids" in item:
        ids = item["npmplus_access_list_ids"] or []
    else:
        ids = [item["access_list_id"]] if item.get("access_list_id") else []
    return [names.get(list_id) or str(list_id) for list_id in ids]


def _auth_request_locations(item: dict) -> dict[str, str]:
    """Return enabled locations with another auth request than their host has."""
    host_value = item.get("npmplus_auth_request")
    differing = {}
    for location in item.get("locations") or []:
        # The second name is from NPMplus up to 2026-12-19.
        if not location.get("enabled", location.get("npmplus_enabled", True)):
            continue
        value = location.get("npmplus_auth_request") or "none"
        if value not in ("global", host_value):
            prefix = location.get("location_type") or ""
            path = location.get("path", "")
            differing[f"{prefix} {path}".strip()] = value
    return differing


@dataclass
class ProxyHostData:
    """A single NPMplus proxy host, with certificate data merged in."""

    id: int
    domain_names: list[str]
    primary_domain: str
    enabled: bool
    forward_scheme: str
    forward_host: str
    forward_port: int | None
    certificate_id: int | None
    ssl_forced: bool
    hsts_enabled: bool
    allow_websocket_upgrade: bool | None
    http2_support: bool | None
    block_exploits: bool | None
    caching_enabled: bool | None
    access_list_id: int | None
    certificate_expires_on: datetime | None = None
    certificate_renewable: bool = False
    certificate_domain_names: list[str] = field(default_factory=list)
    certificate_provider: str | None = None
    nginx_online: bool | None = None
    nginx_error: str | None = None
    access_lists: list[str] = field(default_factory=list)
    # None if NPMplus does not report it.
    auth_request: str | None = None
    auth_request_upstream: str | None = None
    auth_request_locations: dict[str, str] = field(default_factory=dict)

    @property
    def slug(self) -> str:
        return self.primary_domain

    @property
    def ssl_enabled(self) -> bool:
        return self.certificate_id is not None and self.certificate_id != 0

    @property
    def public_url(self) -> str:
        scheme = "https" if (self.ssl_enabled or self.ssl_forced) else "http"
        return f"{scheme}://{self.primary_domain}"

    @property
    def local_url(self) -> str | None:
        """Return where requests go. Files and empty hosts have no URL."""
        if self.forward_scheme in ("path", "empty") or not self.forward_host:
            return None
        port = f":{self.forward_port}" if self.forward_port else ""
        return f"{self.forward_scheme}://{self.forward_host}{port}"


@dataclass
class StreamData:
    """A single NPMplus stream."""

    id: int
    incoming_port: int
    forward_host: str
    forward_port: int
    tcp_forwarding: bool
    udp_forwarding: bool
    enabled: bool
    certificate_id: int | None
    description: str | None = None

    @property
    def slug(self) -> str:
        return f"port_{self.incoming_port}"

    @property
    def protocol(self) -> str:
        if self.tcp_forwarding and self.udp_forwarding:
            return "tcp+udp"
        if self.udp_forwarding:
            return "udp"
        return "tcp"

    @property
    def ssl(self) -> bool:
        return self.certificate_id is not None and self.certificate_id != 0

    @property
    def display_name(self) -> str:
        return self.description if self.description else f"Port {self.incoming_port}"


@dataclass
class DeadHostData:
    """A single NPMplus 404 ("dead") host."""

    id: int
    domain_names: list[str]
    primary_domain: str
    enabled: bool
    certificate_id: int | None
    ssl_forced: bool
    hsts_enabled: bool
    hsts_subdomains: bool
    http2_support: bool | None
    http3_support: bool
    nginx_online: bool | None = None
    nginx_error: str | None = None
    certificate_expires_on: datetime | None = None
    certificate_renewable: bool = False
    certificate_domain_names: list[str] = field(default_factory=list)
    certificate_provider: str | None = None

    @property
    def slug(self) -> str:
        return self.primary_domain

    @property
    def ssl_enabled(self) -> bool:
        return self.certificate_id is not None and self.certificate_id != 0


@dataclass
class RedirectionHostData:
    """A single NPMplus redirection host."""

    id: int
    domain_names: list[str]
    primary_domain: str
    enabled: bool
    forward_domain_name: str
    forward_scheme: str
    forward_http_code: int
    preserve_path: bool
    certificate_id: int | None
    ssl_forced: bool
    block_exploits: bool | None
    hsts_enabled: bool
    hsts_subdomains: bool
    http2_support: bool | None
    http3_support: bool
    nginx_online: bool | None = None
    nginx_error: str | None = None
    certificate_expires_on: datetime | None = None
    certificate_renewable: bool = False
    certificate_domain_names: list[str] = field(default_factory=list)
    certificate_provider: str | None = None

    @property
    def slug(self) -> str:
        return self.primary_domain

    @property
    def ssl_enabled(self) -> bool:
        return self.certificate_id is not None and self.certificate_id != 0

    @property
    def target_url(self) -> str:
        return f"{self.forward_scheme}://{self.forward_domain_name}"


@dataclass
class ServerSummary:
    """Aggregated counters shown on the NPMplus server device."""

    proxy_hosts_total: int = 0
    proxy_hosts_enabled: int = 0
    proxy_hosts_disabled: int = 0
    streams_total: int = 0
    streams_enabled: int = 0
    streams_disabled: int = 0
    dead_hosts_total: int = 0
    dead_hosts_enabled: int = 0
    dead_hosts_disabled: int = 0
    redirection_hosts_total: int = 0
    redirection_hosts_enabled: int = 0
    redirection_hosts_disabled: int = 0
    # Cumulative: a cert expiring in 3 days is counted in both buckets.
    certificates_expiring_14d: int = 0
    certificates_expiring_7d: int = 0
    certificates_expired: int = 0
    access_lists_total: int = 0


@dataclass
class NPMplusData:
    """Container for a single coordinator refresh result."""

    proxy_hosts: dict[int, ProxyHostData] = field(default_factory=dict)
    streams: dict[int, StreamData] = field(default_factory=dict)
    dead_hosts: dict[int, DeadHostData] = field(default_factory=dict)
    redirection_hosts: dict[int, RedirectionHostData] = field(default_factory=dict)
    certificates: dict[int, CertificateData] = field(default_factory=dict)
    access_lists: dict[int, AccessListData] = field(default_factory=dict)
    summary: ServerSummary = field(default_factory=ServerSummary)
    # Earliest upcoming certificate expiration across all certificates
    # (already-expired certificates are excluded - see certificates_expired).
    next_certificate_expiration: datetime | None = None
    # Best-effort NPMplus server version (e.g. "2.11.4"), or None if the
    # backend didn't report it / the request failed. Never blocks a refresh.
    server_version: str | None = None
    # Release that NPMplus recommends or already runs, None if it does not know.
    latest_version: str | None = None


class NPMplusDataUpdateCoordinator(DataUpdateCoordinator[NPMplusData]):
    """Coordinator that polls the NPMplus API."""

    # Registry ID of the server device, which the other devices are linked to.
    server_device_id: str

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: NPMplusClient,
        update_interval,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=update_interval,
        )
        self.entry = entry
        self.client = client
        self._version_check: dict = {}
        self._checked_version: str | None = None
        self._next_version_check = 0.0

    async def _async_check_version(self, server_version: str | None) -> None:
        """Find out about updates now and then, or after NPMplus was updated."""
        updated = server_version != self._checked_version
        if monotonic() < self._next_version_check and not updated:
            return
        self._checked_version = server_version
        self._next_version_check = monotonic() + VERSION_CHECK_INTERVAL
        try:
            self._version_check = await self.client.async_check_version()
        except NPMplusApiError as err:
            self._version_check = {}
            _LOGGER.debug("The latest version is not known: %s", err)

    async def _async_update_data(self) -> NPMplusData:
        try:
            (
                raw_hosts,
                raw_streams,
                raw_certs,
                raw_dead_hosts,
                raw_redirection_hosts,
                raw_access_lists,
            ) = await asyncio.gather(
                self.client.async_get_proxy_hosts(),
                self.client.async_get_streams(),
                self.client.async_get_certificates(),
                self.client.async_get_dead_hosts(),
                self.client.async_get_redirection_hosts(),
                self.client.async_get_access_lists(),
            )
        except NPMplusAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except NPMplusApiError as err:
            raise UpdateFailed(str(err)) from err

        # The server version is purely informational (used by an optional
        # sensor) - never let it fail the whole update.
        try:
            status = await self.client.async_get_status()
        except NPMplusApiError:
            status = {}
        server_version = _extract_server_version(status)
        await self._async_check_version(server_version)
        # NPMplus newer than 2026-12-19 tells its version only here.
        server_version = server_version or self._version_check.get("current")

        certificates = {
            cert["id"]: CertificateData(
                id=cert["id"],
                nice_name=cert.get("nice_name", ""),
                domain_names=cert.get("domain_names", []),
                provider=cert.get("provider", "other"),
                expires_on=_parse_dt(cert.get("expires_on")),
            )
            for cert in raw_certs
        }

        def _cert_for(certificate_id: int | None) -> CertificateData | None:
            return certificates.get(certificate_id) if certificate_id else None

        access_list_names = {
            item["id"]: item.get("name", "") for item in raw_access_lists
        }
        proxy_hosts: dict[int, ProxyHostData] = {}
        for item in raw_hosts:
            domain_names = item.get("domain_names") or ["unknown"]
            certificate_id = item.get("certificate_id") or None
            cert = _cert_for(certificate_id)
            nginx_online, nginx_error = _meta_fields(item)
            proxy_hosts[item["id"]] = ProxyHostData(
                id=item["id"],
                domain_names=domain_names,
                primary_domain=domain_names[0],
                enabled=bool(item.get("enabled", True)),
                forward_scheme=item.get("forward_scheme", "http"),
                forward_host=item.get("forward_host", ""),
                forward_port=item.get("forward_port", 0),
                certificate_id=certificate_id,
                ssl_forced=bool(item.get("ssl_forced", False)),
                hsts_enabled=bool(item.get("hsts_enabled", False)),
                allow_websocket_upgrade=_optional_flag(item, "allow_websocket_upgrade"),
                http2_support=_optional_flag(item, "http2_support"),
                block_exploits=_optional_flag(item, "block_exploits"),
                caching_enabled=_optional_flag(item, "caching_enabled"),
                access_list_id=item.get("access_list_id") or None,
                certificate_expires_on=cert.expires_on if cert else None,
                certificate_renewable=cert.is_renewable if cert else False,
                certificate_domain_names=cert.domain_names if cert else [],
                certificate_provider=cert.provider if cert else None,
                nginx_online=nginx_online,
                nginx_error=nginx_error,
                access_lists=_access_list_names(item, access_list_names),
                auth_request=item.get("npmplus_auth_request"),
                auth_request_upstream=item.get("npmplus_auth_request_upstream") or None,
                auth_request_locations=_auth_request_locations(item),
            )

        streams: dict[int, StreamData] = {}
        for item in raw_streams:
            streams[item["id"]] = StreamData(
                id=item["id"],
                incoming_port=item.get("incoming_port", 0),
                forward_host=item.get("forwarding_host", item.get("forward_host", "")),
                forward_port=item.get("forwarding_port", item.get("forward_port", 0)),
                tcp_forwarding=bool(item.get("tcp_forwarding", True)),
                udp_forwarding=bool(item.get("udp_forwarding", False)),
                enabled=bool(item.get("enabled", True)),
                certificate_id=item.get("certificate_id") or None,
                description=item.get("npmplus_name")
                or item.get("npmplus_description")
                or None,
            )

        dead_hosts: dict[int, DeadHostData] = {}
        for item in raw_dead_hosts:
            domain_names = item.get("domain_names") or ["unknown"]
            certificate_id = item.get("certificate_id") or None
            cert = _cert_for(certificate_id)
            nginx_online, nginx_error = _meta_fields(item)
            dead_hosts[item["id"]] = DeadHostData(
                id=item["id"],
                domain_names=domain_names,
                primary_domain=domain_names[0],
                enabled=bool(item.get("enabled", True)),
                certificate_id=certificate_id,
                ssl_forced=bool(item.get("ssl_forced", False)),
                hsts_enabled=bool(item.get("hsts_enabled", False)),
                hsts_subdomains=bool(item.get("hsts_subdomains", False)),
                http2_support=_optional_flag(item, "http2_support"),
                http3_support=bool(item.get("npmplus_http3_support", False)),
                nginx_online=nginx_online,
                nginx_error=nginx_error,
                certificate_expires_on=cert.expires_on if cert else None,
                certificate_renewable=cert.is_renewable if cert else False,
                certificate_domain_names=cert.domain_names if cert else [],
                certificate_provider=cert.provider if cert else None,
            )

        redirection_hosts: dict[int, RedirectionHostData] = {}
        for item in raw_redirection_hosts:
            domain_names = item.get("domain_names") or ["unknown"]
            certificate_id = item.get("certificate_id") or None
            cert = _cert_for(certificate_id)
            nginx_online, nginx_error = _meta_fields(item)
            redirection_hosts[item["id"]] = RedirectionHostData(
                id=item["id"],
                domain_names=domain_names,
                primary_domain=domain_names[0],
                enabled=bool(item.get("enabled", True)),
                forward_domain_name=item.get("forward_domain_name", ""),
                forward_scheme=item.get("forward_scheme", "http"),
                forward_http_code=item.get("forward_http_code", 301),
                preserve_path=bool(item.get("preserve_path", False)),
                certificate_id=certificate_id,
                ssl_forced=bool(item.get("ssl_forced", False)),
                block_exploits=_optional_flag(item, "block_exploits"),
                hsts_enabled=bool(item.get("hsts_enabled", False)),
                hsts_subdomains=bool(item.get("hsts_subdomains", False)),
                http2_support=_optional_flag(item, "http2_support"),
                http3_support=bool(item.get("npmplus_http3_support", False)),
                nginx_online=nginx_online,
                nginx_error=nginx_error,
                certificate_expires_on=cert.expires_on if cert else None,
                certificate_renewable=cert.is_renewable if cert else False,
                certificate_domain_names=cert.domain_names if cert else [],
                certificate_provider=cert.provider if cert else None,
            )

        access_lists: dict[int, AccessListData] = {}
        for item in raw_access_lists:
            access_lists[item["id"]] = AccessListData(
                id=item["id"],
                name=item.get("name", ""),
                satisfy_any=item.get("satisfy_any", False),
                items_count=len(item.get("items") or []),
            )

        summary = _build_summary(
            proxy_hosts,
            streams,
            dead_hosts,
            redirection_hosts,
            certificates,
            access_lists,
        )
        next_expiration = _next_certificate_expiration(certificates)

        return NPMplusData(
            proxy_hosts=proxy_hosts,
            streams=streams,
            dead_hosts=dead_hosts,
            redirection_hosts=redirection_hosts,
            certificates=certificates,
            access_lists=access_lists,
            summary=summary,
            next_certificate_expiration=next_expiration,
            server_version=server_version,
            latest_version=_latest_version(self._version_check),
        )


def _build_summary(
    proxy_hosts: dict[int, ProxyHostData],
    streams: dict[int, StreamData],
    dead_hosts: dict[int, DeadHostData],
    redirection_hosts: dict[int, RedirectionHostData],
    certificates: dict[int, CertificateData],
    access_lists: dict[int, AccessListData],
) -> ServerSummary:
    summary = ServerSummary()

    summary.proxy_hosts_total = len(proxy_hosts)
    summary.proxy_hosts_enabled = sum(1 for h in proxy_hosts.values() if h.enabled)
    summary.proxy_hosts_disabled = (
        summary.proxy_hosts_total - summary.proxy_hosts_enabled
    )

    summary.streams_total = len(streams)
    summary.streams_enabled = sum(1 for s in streams.values() if s.enabled)
    summary.streams_disabled = summary.streams_total - summary.streams_enabled

    summary.dead_hosts_total = len(dead_hosts)
    summary.dead_hosts_enabled = sum(1 for h in dead_hosts.values() if h.enabled)
    summary.dead_hosts_disabled = summary.dead_hosts_total - summary.dead_hosts_enabled

    summary.redirection_hosts_total = len(redirection_hosts)
    summary.redirection_hosts_enabled = sum(
        1 for h in redirection_hosts.values() if h.enabled
    )
    summary.redirection_hosts_disabled = (
        summary.redirection_hosts_total - summary.redirection_hosts_enabled
    )

    summary.access_lists_total = len(access_lists)

    now = datetime.now(UTC)
    for cert in certificates.values():
        if not cert.expires_on:
            continue
        delta_days = (cert.expires_on - now).days
        if delta_days < 0:
            summary.certificates_expired += 1
            continue
        # Cumulative buckets: something expiring in 5 days is "expiring
        # within 7 days" *and* "expiring within 14 days".
        if delta_days <= CERT_EXPIRY_WARNING_DAYS:
            summary.certificates_expiring_14d += 1
        if delta_days <= CERT_EXPIRY_CRITICAL_DAYS:
            summary.certificates_expiring_7d += 1

    return summary


def _extract_server_version(status: dict) -> str | None:
    """Pull a human-readable version string out of the API root response.

    The shape isn't consistent across forks/versions:
    - Upstream nginx-proxy-manager returns a nested object,
      e.g. {"version": {"major": 2, "minor": 9, "revision": 9}}.
    - NPMplus returns a single string,
      e.g. {"version": "2026-07-24-r1-a30a954-2.15.1"}.
    Both are handled; anything else (missing field, unexpected type,
    request failure upstream) results in None, which the version sensor
    just shows as "unknown".
    """
    if not isinstance(status, dict):
        return None
    version = status.get("version")
    if isinstance(version, str) and version:
        return version
    if isinstance(version, dict):
        parts = [version.get("major"), version.get("minor"), version.get("revision")]
        if parts[0] is not None:
            return ".".join(str(p) for p in parts if p is not None)
    return None


def release_of(version: str | None) -> str | None:
    """Return the release that a full version is built from.

    "2026-12-19-r1-2587d0b-2.15.1" is a build of the release "2026-12-19-r1".
    """
    match = re.match(r"\d{4}-\d{2}-\d{2}(-r\d+)?", version or "")
    return match.group(0) if match else version


def _latest_version(check: dict) -> str | None:
    """Return the latest release, if NPMplus knows it."""
    latest = check.get("latest")
    if not latest or latest == "unknown":
        return None
    # Development builds are newer than the latest release.
    return latest if check.get("update_available") else release_of(check.get("current"))


def _next_certificate_expiration(
    certificates: dict[int, CertificateData],
) -> datetime | None:
    now = datetime.now(UTC)
    upcoming = [
        cert.expires_on
        for cert in certificates.values()
        if cert.expires_on and cert.expires_on > now
    ]
    return min(upcoming) if upcoming else None


# Type alias used to type-hint `entry.runtime_data` across the integration,
# e.g. `async def async_setup_entry(hass, entry: NPMplusConfigEntry) -> bool`.
NPMplusConfigEntry = ConfigEntry[NPMplusDataUpdateCoordinator]
