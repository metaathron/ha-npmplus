"""The NPMplus integration."""

from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_USERNAME,
    Platform,
)
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType
import voluptuous as vol

from .api import NPMplusApiError, NPMplusClient
from .const import (
    ATTR_CERTIFICATE_ID,
    ATTR_CONFIG_ENTRY_ID,
    CONF_SCAN_INTERVAL,
    CONF_VERIFY_SSL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    SERVICE_REFRESH,
    SERVICE_RENEW_CERTIFICATE,
)
from .coordinator import NPMplusConfigEntry, NPMplusDataUpdateCoordinator
from .entity import server_device_fields

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.SWITCH,
    Platform.BINARY_SENSOR,
    Platform.SENSOR,
    Platform.BUTTON,
]

# Unique-id prefixes for entities that live on a *shared* device (Streams,
# 404 Hosts, Redirection Hosts). These are pruned at the entity level.
# Proxy hosts get their own per-host device and are pruned at the device
# level instead (see _async_prune_stale).
_SHARED_DEVICE_ENTITY_PREFIXES = ("stream_", "dead_", "redirect_")

_REFRESH_SCHEMA = vol.Schema({vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string})
_RENEW_CERTIFICATE_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Required(ATTR_CERTIFICATE_ID): vol.Coerce(int),
    }
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register NPMplus services once, regardless of how many entries exist."""

    def _target_entries(entry_id: str | None) -> list[ConfigEntry]:
        entries = hass.config_entries.async_entries(DOMAIN)
        if entry_id is not None:
            entries = [e for e in entries if e.entry_id == entry_id]
            if not entries:
                raise ServiceValidationError(
                    f"No NPMplus config entry found with id '{entry_id}'"
                )
        loaded = [e for e in entries if e.state is ConfigEntryState.LOADED]
        if not loaded:
            raise ServiceValidationError("No loaded NPMplus config entry to target")
        return loaded

    async def _handle_refresh(call: ServiceCall) -> None:
        for entry in _target_entries(call.data.get(ATTR_CONFIG_ENTRY_ID)):
            coordinator: NPMplusDataUpdateCoordinator = entry.runtime_data
            await coordinator.async_request_refresh()

    async def _handle_renew_certificate(call: ServiceCall) -> None:
        certificate_id = call.data[ATTR_CERTIFICATE_ID]
        for entry in _target_entries(call.data[ATTR_CONFIG_ENTRY_ID]):
            coordinator: NPMplusDataUpdateCoordinator = entry.runtime_data
            try:
                await coordinator.client.async_renew_certificate(certificate_id)
            except NPMplusApiError as err:
                raise HomeAssistantError(
                    f"Could not renew certificate {certificate_id}: {err}"
                ) from err
            await coordinator.async_request_refresh()

    if not hass.services.has_service(DOMAIN, SERVICE_REFRESH):
        hass.services.async_register(
            DOMAIN, SERVICE_REFRESH, _handle_refresh, schema=_REFRESH_SCHEMA
        )
    if not hass.services.has_service(DOMAIN, SERVICE_RENEW_CERTIFICATE):
        hass.services.async_register(
            DOMAIN,
            SERVICE_RENEW_CERTIFICATE,
            _handle_renew_certificate,
            schema=_RENEW_CERTIFICATE_SCHEMA,
        )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: NPMplusConfigEntry) -> bool:
    """Set up NPMplus from a config entry."""
    session = async_get_clientsession(hass, verify_ssl=entry.data[CONF_VERIFY_SSL])
    client = NPMplusClient(
        host=entry.data[CONF_HOST],
        port=entry.data[CONF_PORT],
        identity=entry.data[CONF_USERNAME],
        secret=entry.data[CONF_PASSWORD],
        verify_ssl=entry.data[CONF_VERIFY_SSL],
        session=session,
    )

    scan_interval = entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
    coordinator = NPMplusDataUpdateCoordinator(
        hass, entry, client, timedelta(seconds=scan_interval)
    )
    await coordinator.async_config_entry_first_refresh()

    # Registered up front, so that the other devices can be linked to it.
    coordinator.server_device_id = (
        dr.async_get(hass)
        .async_get_or_create(
            config_entry_id=entry.entry_id, **server_device_fields(entry)
        )
        .id
    )
    entry.runtime_data = coordinator

    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    # Device/entity pruning and device-name sync are relatively expensive
    # (they walk the whole device/entity registry) and only ever need to run
    # when the *set* of proxy hosts / streams / 404 hosts / redirection hosts
    # actually changed - not on every single poll. Track the last-seen id
    # sets and skip the walk when nothing changed.
    _last_ids: tuple[frozenset[int], ...] | None = None

    @callback
    def _on_coordinator_update() -> None:
        nonlocal _last_ids
        current_ids = (
            frozenset(coordinator.data.proxy_hosts),
            frozenset(coordinator.data.streams),
            frozenset(coordinator.data.dead_hosts),
            frozenset(coordinator.data.redirection_hosts),
        )
        if current_ids == _last_ids:
            return
        _last_ids = current_ids
        _async_prune_stale(hass, entry, coordinator)

    @callback
    def _on_coordinator_update_names() -> None:
        # Domain renames can happen without the *set* of host ids changing,
        # so this runs on every refresh, but it's cheap (a handful of string
        # comparisons against the already-fetched device registry entries).
        _async_sync_proxy_device_names(hass, entry, coordinator)

    entry.async_on_unload(coordinator.async_add_listener(_on_coordinator_update))
    entry.async_on_unload(coordinator.async_add_listener(_on_coordinator_update_names))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: NPMplusConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_update_listener(
    hass: HomeAssistant, entry: NPMplusConfigEntry
) -> None:
    """Reload the entry when options (e.g. scan interval) change."""
    await hass.config_entries.async_reload(entry.entry_id)


def _async_sync_proxy_device_names(
    hass: HomeAssistant,
    entry: NPMplusConfigEntry,
    coordinator: NPMplusDataUpdateCoordinator,
) -> None:
    """Keep each proxy host device's name in sync with its primary domain.

    The device name is set once when the device is first created (see
    entity.py). If the primary domain of a proxy host changes later in
    NPMplus, the device would otherwise keep showing the old domain forever.
    """
    try:
        device_registry = dr.async_get(hass)
        proxy_prefix = f"{entry.entry_id}_proxy_"
        for device in dr.async_entries_for_config_entry(
            device_registry, entry.entry_id
        ):
            for device_domain, identifier in device.identifiers:
                if device_domain != DOMAIN or not identifier.startswith(proxy_prefix):
                    continue
                host_id_str = identifier[len(proxy_prefix) :]
                if not host_id_str.isdigit():
                    continue
                host = coordinator.data.proxy_hosts.get(int(host_id_str))
                if (
                    host
                    and device.name_by_user is None
                    and device.name != host.primary_domain
                ):
                    device_registry.async_update_device(
                        device.id, name=host.primary_domain
                    )
    except Exception:  # noqa: BLE001
        _LOGGER.exception("Error while syncing NPMplus proxy host device names")


def _async_prune_stale(
    hass: HomeAssistant,
    entry: NPMplusConfigEntry,
    coordinator: NPMplusDataUpdateCoordinator,
) -> None:
    """Remove devices/entities that no longer exist in NPMplus.

    Runs whenever the set of known proxy hosts / streams / 404 hosts /
    redirection hosts changes.

    - Proxy hosts each have their own device, so when a host disappears from
      NPMplus we remove the whole device (which cascades to all of its
      entities automatically).
    - Streams, 404 hosts and redirection hosts share a single device each
      ("Streams", "404 Hosts", "Redirection Hosts"), so those are pruned at
      the entity level instead of removing the shared device.
    """
    try:
        device_registry = dr.async_get(hass)
        entity_registry = er.async_get(hass)

        current_host_ids = set(coordinator.data.proxy_hosts)
        current_stream_ids = set(coordinator.data.streams)
        current_dead_host_ids = set(coordinator.data.dead_hosts)
        current_redirection_host_ids = set(coordinator.data.redirection_hosts)

        proxy_prefix = f"{entry.entry_id}_proxy_"
        removed_devices = 0
        for device in dr.async_entries_for_config_entry(
            device_registry, entry.entry_id
        ):
            for device_domain, identifier in device.identifiers:
                if device_domain != DOMAIN or not identifier.startswith(proxy_prefix):
                    continue
                host_id_str = identifier[len(proxy_prefix) :]
                if not host_id_str.isdigit():
                    continue
                if int(host_id_str) not in current_host_ids:
                    _LOGGER.debug(
                        "Removing stale NPMplus proxy host device %s (id=%s)",
                        device.name,
                        host_id_str,
                    )
                    device_registry.async_remove_device(device.id)
                    removed_devices += 1

        current_by_prefix = {
            "stream_": current_stream_ids,
            "dead_": current_dead_host_ids,
            "redirect_": current_redirection_host_ids,
        }

        removed_entities = 0
        for reg_entry in er.async_entries_for_config_entry(
            entity_registry, entry.entry_id
        ):
            unique_id = reg_entry.unique_id
            # unique_id format: "<entry_id>_<prefix><item_id>_<suffix>"
            if not unique_id.startswith(f"{entry.entry_id}_"):
                continue
            remainder = unique_id[len(entry.entry_id) + 1 :]
            for prefix, current_ids in current_by_prefix.items():
                if not remainder.startswith(prefix):
                    continue
                item_id_str = remainder[len(prefix) :].split("_", 1)[0]
                if item_id_str.isdigit() and int(item_id_str) not in current_ids:
                    _LOGGER.debug(
                        "Removing stale NPMplus entity %s (unique_id=%s)",
                        reg_entry.entity_id,
                        unique_id,
                    )
                    entity_registry.async_remove(reg_entry.entity_id)
                    removed_entities += 1
                break

        if removed_devices or removed_entities:
            _LOGGER.info(
                "NPMplus cleanup: removed %d device(s) and %d entity/entities "
                "no longer present on the server",
                removed_devices,
                removed_entities,
            )
    except Exception:  # noqa: BLE001
        _LOGGER.exception("Error while pruning stale NPMplus devices/entities")
