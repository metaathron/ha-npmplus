"""Binary sensor entities for NPMplus proxy, 404 and redirection hosts."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import PREFIX_DEAD_HOST, PREFIX_PROXY, PREFIX_REDIRECTION_HOST
from .coordinator import NPMplusConfigEntry, NPMplusDataUpdateCoordinator
from .entity import (
    NPMplusDeadHostEntity,
    NPMplusProxyHostEntity,
    NPMplusRedirectionHostEntity,
    unique_domain_slug,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NPMplusConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: NPMplusDataUpdateCoordinator = entry.runtime_data

    known_host_ids: set[int] = set()
    known_dead_host_ids: set[int] = set()
    known_redirection_host_ids: set[int] = set()

    @callback
    def _add_new_entities() -> None:
        entities: list[BinarySensorEntity] = []

        new_host_ids = set(coordinator.data.proxy_hosts) - known_host_ids
        if new_host_ids:
            known_host_ids.update(new_host_ids)
            for host_id in new_host_ids:
                entities.append(ProxyHostSslEnabledSensor(coordinator, entry, host_id))
                entities.append(ProxyHostForceHttpsSensor(coordinator, entry, host_id))
                entities.append(
                    ProxyHostNginxProblemSensor(coordinator, entry, host_id)
                )

        new_dead_host_ids = set(coordinator.data.dead_hosts) - known_dead_host_ids
        if new_dead_host_ids:
            known_dead_host_ids.update(new_dead_host_ids)
            for host_id in new_dead_host_ids:
                entities.append(DeadHostNginxProblemSensor(coordinator, entry, host_id))

        new_redirection_host_ids = (
            set(coordinator.data.redirection_hosts) - known_redirection_host_ids
        )
        if new_redirection_host_ids:
            known_redirection_host_ids.update(new_redirection_host_ids)
            for host_id in new_redirection_host_ids:
                entities.append(
                    RedirectionHostNginxProblemSensor(coordinator, entry, host_id)
                )

        if entities:
            async_add_entities(entities)

    _add_new_entities()
    entry.async_on_unload(coordinator.async_add_listener(_add_new_entities))


class _ProxyHostBinarySensorBase(NPMplusProxyHostEntity, BinarySensorEntity):
    _suffix = "binary"

    def __init__(
        self,
        coordinator: NPMplusDataUpdateCoordinator,
        entry: ConfigEntry,
        host_id: int,
    ) -> None:
        super().__init__(coordinator, entry, host_id, self._suffix)
        domain_slug = unique_domain_slug(coordinator.data.proxy_hosts, host_id)
        self.entity_id = f"binary_sensor.{PREFIX_PROXY}_{domain_slug}_{self._suffix}"


class ProxyHostSslEnabledSensor(_ProxyHostBinarySensorBase):
    """Whether the proxy host has an SSL certificate assigned."""

    _suffix = "ssl_enabled"
    _attr_translation_key = "proxy_ssl_enabled"
    _attr_icon = "mdi:lock-check-outline"

    @property
    def is_on(self) -> bool | None:
        host = self.proxy_host
        return host.ssl_enabled if host else None


class ProxyHostForceHttpsSensor(_ProxyHostBinarySensorBase):
    """Whether HTTPS is forced (ssl_forced) for the proxy host."""

    _suffix = "force_https"
    _attr_translation_key = "proxy_force_https"

    @property
    def is_on(self) -> bool | None:
        host = self.proxy_host
        return host.ssl_forced if host else None


class ProxyHostNginxProblemSensor(_ProxyHostBinarySensorBase):
    """Whether nginx failed to load this proxy host's config.

    NPMplus reports `nginx_online`/`nginx_err` per host (whether nginx
    itself could load and apply the config for that host) independently of
    the enabled/disabled switch state. This surfaces it as a proper
    PROBLEM binary sensor (so it shows up in "Problem" areas/alerts and has
    history) instead of only as a switch attribute.
    """

    _suffix = "nginx_problem"
    _attr_translation_key = "proxy_nginx_problem"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    @property
    def is_on(self) -> bool | None:
        host = self.proxy_host
        if host is None or host.nginx_online is None:
            return None
        return not host.nginx_online

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        host = self.proxy_host
        if not host:
            return {}
        return {"nginx_error": host.nginx_error}


class _DeadHostBinarySensorBase(NPMplusDeadHostEntity, BinarySensorEntity):
    _suffix = "binary"

    def __init__(
        self,
        coordinator: NPMplusDataUpdateCoordinator,
        entry: ConfigEntry,
        host_id: int,
    ) -> None:
        super().__init__(coordinator, entry, host_id, self._suffix)
        domain_slug = unique_domain_slug(coordinator.data.dead_hosts, host_id)
        self.entity_id = (
            f"binary_sensor.{PREFIX_DEAD_HOST}_{domain_slug}_{self._suffix}"
        )


class DeadHostNginxProblemSensor(_DeadHostBinarySensorBase):
    """Whether nginx failed to load this 404 host's config."""

    _suffix = "nginx_problem"
    _attr_translation_key = "dead_host_nginx_problem"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    @property
    def is_on(self) -> bool | None:
        host = self.dead_host
        if host is None or host.nginx_online is None:
            return None
        return not host.nginx_online

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        host = self.dead_host
        if not host:
            return {}
        return {"nginx_error": host.nginx_error}


class _RedirectionHostBinarySensorBase(
    NPMplusRedirectionHostEntity, BinarySensorEntity
):
    _suffix = "binary"

    def __init__(
        self,
        coordinator: NPMplusDataUpdateCoordinator,
        entry: ConfigEntry,
        host_id: int,
    ) -> None:
        super().__init__(coordinator, entry, host_id, self._suffix)
        domain_slug = unique_domain_slug(coordinator.data.redirection_hosts, host_id)
        self.entity_id = (
            f"binary_sensor.{PREFIX_REDIRECTION_HOST}_{domain_slug}_{self._suffix}"
        )


class RedirectionHostNginxProblemSensor(_RedirectionHostBinarySensorBase):
    """Whether nginx failed to load this redirection host's config."""

    _suffix = "nginx_problem"
    _attr_translation_key = "redirection_host_nginx_problem"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    @property
    def is_on(self) -> bool | None:
        host = self.redirection_host
        if host is None or host.nginx_online is None:
            return None
        return not host.nginx_online

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        host = self.redirection_host
        if not host:
            return {}
        return {"nginx_error": host.nginx_error}
