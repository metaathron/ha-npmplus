"""Sensor entities for NPMplus: per-host sensors and server-wide summary."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import PREFIX_PROXY
from .coordinator import NPMplusConfigEntry, NPMplusDataUpdateCoordinator
from .entity import (
    NPMplusProxyHostEntity,
    NPMplusServerEntity,
    take_new_ids,
    unique_domain_slug,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NPMplusConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: NPMplusDataUpdateCoordinator = entry.runtime_data

    known_host_ids: set[int] = set()
    server_entities_added = False

    @callback
    def _add_new_entities() -> None:
        nonlocal server_entities_added
        entities: list[SensorEntity] = []

        new_host_ids = take_new_ids(known_host_ids, coordinator.data.proxy_hosts)
        if new_host_ids:
            for host_id in new_host_ids:
                entities.append(
                    ProxyHostCertificateExpirationSensor(coordinator, entry, host_id)
                )
                entities.append(
                    ProxyHostCertificateDaysRemainingSensor(coordinator, entry, host_id)
                )
                entities.append(ProxyHostPublicUrlSensor(coordinator, entry, host_id))
                entities.append(ProxyHostLocalUrlSensor(coordinator, entry, host_id))
                if coordinator.data.proxy_hosts[host_id].auth_request is not None:
                    entities.append(
                        ProxyHostAuthRequestSensor(coordinator, entry, host_id)
                    )

        if not server_entities_added:
            server_entities_added = True
            entities.extend(_build_server_sensors(coordinator, entry))

        if entities:
            async_add_entities(entities)

    _add_new_entities()
    entry.async_on_unload(coordinator.async_add_listener(_add_new_entities))


# (field_name, icon) pairs. The friendly name comes from
# translations/*.json via translation_key=field_name.
_SUMMARY_SENSORS: list[tuple[str, str]] = [
    ("proxy_hosts_total", "mdi:server"),
    ("proxy_hosts_enabled", "mdi:server-network"),
    ("proxy_hosts_disabled", "mdi:server-off"),
    ("streams_total", "mdi:swap-horizontal"),
    ("streams_enabled", "mdi:swap-horizontal-bold"),
    ("streams_disabled", "mdi:swap-horizontal-circle-outline"),
    ("dead_hosts_total", "mdi:server-remove"),
    ("dead_hosts_enabled", "mdi:server-remove"),
    ("dead_hosts_disabled", "mdi:server-off"),
    ("redirection_hosts_total", "mdi:arrow-right-bold-box-outline"),
    ("redirection_hosts_enabled", "mdi:arrow-right-bold-box-outline"),
    ("redirection_hosts_disabled", "mdi:server-off"),
    ("certificates_expiring_14d", "mdi:certificate-outline"),
    ("certificates_expiring_7d", "mdi:alert-outline"),
    ("certificates_expired", "mdi:alert-circle-outline"),
    ("access_lists_total", "mdi:account-lock-outline"),
]


def _build_server_sensors(
    coordinator: NPMplusDataUpdateCoordinator, entry: ConfigEntry
) -> list[SensorEntity]:
    sensors: list[SensorEntity] = [
        ServerSummarySensor(coordinator, entry, field_name, icon)
        for field_name, icon in _SUMMARY_SENSORS
    ]
    sensors.append(ServerNextCertificateExpirationSensor(coordinator, entry))
    sensors.append(ServerVersionSensor(coordinator, entry))
    return sensors


class _ProxyHostSensorBase(NPMplusProxyHostEntity, SensorEntity):
    _suffix = "sensor"

    def __init__(
        self,
        coordinator: NPMplusDataUpdateCoordinator,
        entry: ConfigEntry,
        host_id: int,
    ) -> None:
        super().__init__(coordinator, entry, host_id, self._suffix)
        domain_slug = unique_domain_slug(coordinator.data.proxy_hosts, host_id)
        self.entity_id = f"sensor.{PREFIX_PROXY}_{domain_slug}_{self._suffix}"


class ProxyHostCertificateExpirationSensor(_ProxyHostSensorBase):
    """Expiration timestamp of the certificate assigned to this host."""

    _suffix = "certificate_expiration"
    _attr_translation_key = "proxy_certificate_expiration"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:certificate"

    @property
    def native_value(self):
        host = self.proxy_host
        return host.certificate_expires_on if host else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        host = self.proxy_host
        if not host:
            return {}
        return {
            "certificate_id": host.certificate_id,
            "certificate_domain_names": host.certificate_domain_names,
            "certificate_provider": host.certificate_provider,
            "certificate_renewable": host.certificate_renewable,
        }


class ProxyHostCertificateDaysRemainingSensor(_ProxyHostSensorBase):
    """Days remaining until the certificate assigned to this host expires.

    Negative values mean the certificate has already expired. This is often
    more convenient for automations/thresholds than computing a delta from
    the timestamp sensor.
    """

    _suffix = "certificate_days_remaining"
    _attr_translation_key = "proxy_certificate_days_remaining"
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.DAYS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:certificate-outline"

    @property
    def native_value(self) -> int | None:
        host = self.proxy_host
        if not host or not host.certificate_expires_on:
            return None
        delta = host.certificate_expires_on - datetime.now(UTC)
        return delta.days


class ProxyHostPublicUrlSensor(_ProxyHostSensorBase):
    """Public URL of the proxy host.

    The state is the URL itself so it can be used directly in automations,
    scripts, or as a clickable link (e.g. via a markdown card) in Lovelace.
    """

    _suffix = "public_url"
    _attr_translation_key = "proxy_public_url"
    _attr_icon = "mdi:web"

    @property
    def native_value(self) -> str | None:
        host = self.proxy_host
        return host.public_url if host else None


class ProxyHostLocalUrlSensor(_ProxyHostSensorBase):
    """Local (upstream) URL the proxy host forwards to."""

    _suffix = "local_url"
    _attr_translation_key = "proxy_local_url"
    _attr_icon = "mdi:lan-connect"

    @property
    def native_value(self) -> str | None:
        host = self.proxy_host
        return host.local_url if host else None


class ProxyHostAuthRequestSensor(_ProxyHostSensorBase):
    """Which service checks visitors of the host, or none.

    This is what is selected in NPMplus. An auth_request written by hand in
    the advanced config is not reported by the API.
    """

    _suffix = "auth_request"
    _attr_translation_key = "proxy_auth_request"
    _attr_icon = "mdi:shield-account-outline"

    @property
    def native_value(self) -> str | None:
        host = self.proxy_host
        return host.auth_request if host else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        host = self.proxy_host
        if not host:
            return {}
        return {
            "upstream": host.auth_request_upstream,
            "differing_locations": host.auth_request_locations,
        }


class ServerSummarySensor(NPMplusServerEntity, SensorEntity):
    """A single counter from the aggregated NPMplus summary."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        coordinator: NPMplusDataUpdateCoordinator,
        entry: ConfigEntry,
        field_name: str,
        icon: str,
    ) -> None:
        super().__init__(coordinator, entry, field_name)
        self._attr_translation_key = field_name
        self._field_name = field_name
        self._attr_icon = icon
        self.entity_id = f"sensor.npmplus_{field_name}"

    @property
    def native_value(self) -> int:
        return getattr(self.coordinator.data.summary, self._field_name)


class ServerNextCertificateExpirationSensor(NPMplusServerEntity, SensorEntity):
    """Earliest upcoming certificate expiration across the whole server.

    One entity instead of having to scan every proxy host's own certificate
    expiration sensor to figure out what's next.
    """

    _attr_translation_key = "next_certificate_expiration"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:certificate-outline"

    def __init__(
        self, coordinator: NPMplusDataUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry, "next_certificate_expiration")
        self.entity_id = "sensor.npmplus_next_certificate_expiration"

    @property
    def native_value(self):
        return self.coordinator.data.next_certificate_expiration


class ServerVersionSensor(NPMplusServerEntity, SensorEntity):
    """Best-effort NPMplus server version, if the backend reports one.

    Not all NPMplus/nginx-proxy-manager versions expose this the same way,
    so the state may be `unknown` on some setups - that's expected, not a
    bug.
    """

    _attr_translation_key = "server_version"
    _attr_icon = "mdi:information-outline"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = True

    def __init__(
        self, coordinator: NPMplusDataUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry, "version")
        self.entity_id = "sensor.npmplus_server_version"

    @property
    def native_value(self) -> str | None:
        return self.coordinator.data.server_version
