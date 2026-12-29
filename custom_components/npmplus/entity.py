"""Base entity classes shared by all NPMplus platforms."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import slugify

from .const import (
    DEVICE_DEAD_HOSTS,
    DEVICE_REDIRECTION_HOSTS,
    DEVICE_SERVER,
    DEVICE_STREAMS,
    DOMAIN,
    MANUFACTURER,
)
from .coordinator import NPMplusDataUpdateCoordinator


def server_device_fields(entry: ConfigEntry) -> dict[str, Any]:
    """Describe the device representing the NPMplus server itself."""
    return {
        "identifiers": {(DOMAIN, f"{entry.entry_id}_{DEVICE_SERVER}")},
        "name": "NPMplus",
        "manufacturer": MANUFACTURER,
        "configuration_url": f"https://{entry.data['host']}:{entry.data['port']}",
        "model": "NPMplus server",
    }


def server_device_info(entry: ConfigEntry) -> DeviceInfo:
    """Device representing the NPMplus server itself."""
    return DeviceInfo(**server_device_fields(entry))


def streams_device_info(entry: ConfigEntry) -> DeviceInfo:
    """Shared device for all stream entities."""
    return DeviceInfo(
        identifiers={(DOMAIN, f"{entry.entry_id}_{DEVICE_STREAMS}")},
        name="Streams",
        manufacturer=MANUFACTURER,
        via_device_id=entry.runtime_data.server_device_id,
        model="NPMplus streams",
    )


def dead_hosts_device_info(entry: ConfigEntry) -> DeviceInfo:
    """Shared device for all 404 ("dead") host entities."""
    return DeviceInfo(
        identifiers={(DOMAIN, f"{entry.entry_id}_{DEVICE_DEAD_HOSTS}")},
        name="404 Hosts",
        manufacturer=MANUFACTURER,
        via_device_id=entry.runtime_data.server_device_id,
        model="NPMplus 404 hosts",
    )


def redirection_hosts_device_info(entry: ConfigEntry) -> DeviceInfo:
    """Shared device for all redirection host entities."""
    return DeviceInfo(
        identifiers={(DOMAIN, f"{entry.entry_id}_{DEVICE_REDIRECTION_HOSTS}")},
        name="Redirection Hosts",
        manufacturer=MANUFACTURER,
        via_device_id=entry.runtime_data.server_device_id,
        model="NPMplus redirection hosts",
    )


def proxy_host_device_info(entry: ConfigEntry, host_id: int, domain: str) -> DeviceInfo:
    """Per-proxy-host device."""
    return DeviceInfo(
        identifiers={(DOMAIN, f"{entry.entry_id}_proxy_{host_id}")},
        name=domain,
        manufacturer=MANUFACTURER,
        via_device_id=entry.runtime_data.server_device_id,
        model="NPMplus proxy host",
    )


def unique_domain_slug(items: dict[int, Any], item_id: int) -> str:
    """Slugify `items[item_id].primary_domain`, disambiguating collisions.

    Two hosts with different domains can slugify to the same string (e.g.
    "a.example.com" and "a_example.com" both become "a_example_com"). Since
    entity_id is derived from this slug, a silent collision would mean the
    second host's entity clobbers the first host's. This checks the *current*
    full set of hosts of this type and appends the numeric host id whenever
    another host shares the same base slug, so both stay unique and stable
    regardless of load order.
    """
    target = items.get(item_id)
    if target is None:
        return f"host_{item_id}"
    base = slugify(target.primary_domain)
    for other_id, other in items.items():
        if other_id != item_id and slugify(other.primary_domain) == base:
            return f"{base}_{item_id}"
    return base


def take_new_ids(known: set[int], current: Iterable[int]) -> set[int]:
    """Return the IDs that were not known, and remember exactly the current ones.

    IDs that are gone are forgotten, so that something that comes back (after
    restoring a backup of NPMplus) gets its entities again.
    """
    new = set(current) - known
    known.clear()
    known.update(current)
    return new


class NPMplusEntity(CoordinatorEntity[NPMplusDataUpdateCoordinator]):
    """Common base for all NPMplus entities."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: NPMplusDataUpdateCoordinator,
        entry: ConfigEntry,
        unique_id_suffix: str,
    ) -> None:
        super().__init__(coordinator)
        self.entry = entry
        self._attr_unique_id = f"{entry.entry_id}_{unique_id_suffix}"


class NPMplusProxyHostEntity(NPMplusEntity):
    """Base for entities that belong to a single proxy host device."""

    def __init__(
        self,
        coordinator: NPMplusDataUpdateCoordinator,
        entry: ConfigEntry,
        host_id: int,
        unique_id_suffix: str,
    ) -> None:
        self.host_id = host_id
        super().__init__(coordinator, entry, f"proxy_{host_id}_{unique_id_suffix}")
        host = coordinator.data.proxy_hosts.get(host_id)
        domain = host.primary_domain if host else f"host {host_id}"
        self._attr_device_info = proxy_host_device_info(entry, host_id, domain)

    @property
    def proxy_host(self):
        """Return the current ProxyHostData, or None if it was removed."""
        return self.coordinator.data.proxy_hosts.get(self.host_id)

    @property
    def available(self) -> bool:
        return super().available and self.proxy_host is not None


class NPMplusStreamEntity(NPMplusEntity):
    """Base for entities that belong to the shared Streams device."""

    def __init__(
        self,
        coordinator: NPMplusDataUpdateCoordinator,
        entry: ConfigEntry,
        stream_id: int,
        unique_id_suffix: str,
    ) -> None:
        self.stream_id = stream_id
        super().__init__(coordinator, entry, f"stream_{stream_id}_{unique_id_suffix}")
        self._attr_device_info = streams_device_info(entry)

    @property
    def stream(self):
        """Return the current StreamData, or None if it was removed."""
        return self.coordinator.data.streams.get(self.stream_id)

    @property
    def available(self) -> bool:
        return super().available and self.stream is not None


class _NamedAfterDomain(NPMplusEntity):
    """An entity on a shared device, named after the domain of its host."""

    @callback
    def _handle_coordinator_update(self) -> None:
        # Home Assistant computes the name once. Forget it, the domain may change.
        self.__dict__.pop("name", None)
        super()._handle_coordinator_update()


class NPMplusDeadHostEntity(_NamedAfterDomain):
    """Base for entities that belong to the shared 404 Hosts device."""

    def __init__(
        self,
        coordinator: NPMplusDataUpdateCoordinator,
        entry: ConfigEntry,
        host_id: int,
        unique_id_suffix: str,
    ) -> None:
        self.host_id = host_id
        super().__init__(coordinator, entry, f"dead_{host_id}_{unique_id_suffix}")
        self._attr_device_info = dead_hosts_device_info(entry)

    @property
    def dead_host(self):
        """Return the current DeadHostData, or None if it was removed."""
        return self.coordinator.data.dead_hosts.get(self.host_id)

    @property
    def available(self) -> bool:
        return super().available and self.dead_host is not None

    @property
    def translation_placeholders(self) -> dict[str, str]:
        """Fill in `{domain}` in translated entity names.

        All 404 hosts share one device ("404 Hosts"), so the entity name is
        the only thing that tells two hosts - or a host's switch vs. its
        binary_sensor vs. its button - apart. This is read live from the
        coordinator, so it follows a domain rename in NPMplus automatically.
        """
        host = self.dead_host
        return {"domain": host.primary_domain if host else f"host {self.host_id}"}


class NPMplusRedirectionHostEntity(_NamedAfterDomain):
    """Base for entities that belong to the shared Redirection Hosts device."""

    def __init__(
        self,
        coordinator: NPMplusDataUpdateCoordinator,
        entry: ConfigEntry,
        host_id: int,
        unique_id_suffix: str,
    ) -> None:
        self.host_id = host_id
        super().__init__(coordinator, entry, f"redirect_{host_id}_{unique_id_suffix}")
        self._attr_device_info = redirection_hosts_device_info(entry)

    @property
    def redirection_host(self):
        """Return the current RedirectionHostData, or None if it was removed."""
        return self.coordinator.data.redirection_hosts.get(self.host_id)

    @property
    def available(self) -> bool:
        return super().available and self.redirection_host is not None

    @property
    def translation_placeholders(self) -> dict[str, str]:
        """Fill in `{domain}` in translated entity names (see NPMplusDeadHostEntity)."""
        host = self.redirection_host
        return {"domain": host.primary_domain if host else f"host {self.host_id}"}


class NPMplusServerEntity(NPMplusEntity):
    """Base for entities on the aggregate NPMplus server device."""

    def __init__(
        self,
        coordinator: NPMplusDataUpdateCoordinator,
        entry: ConfigEntry,
        unique_id_suffix: str,
    ) -> None:
        super().__init__(coordinator, entry, f"server_{unique_id_suffix}")
        self._attr_device_info = server_device_info(entry)
