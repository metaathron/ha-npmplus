"""Update entity for NPMplus itself."""

from __future__ import annotations

from homeassistant.components.update import UpdateEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coordinator import (
    NPMplusConfigEntry,
    NPMplusDataUpdateCoordinator,
    release_of,
)
from .entity import NPMplusServerEntity

RELEASES_URL = "https://github.com/ZoeyVid/NPMplus/releases"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: NPMplusConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    async_add_entities([ServerUpdateEntity(entry.runtime_data, entry)])


class ServerUpdateEntity(NPMplusServerEntity, UpdateEntity):
    """Tells about a new release. It cannot install it, that is up to Docker."""

    _attr_translation_key = "server_update"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_title = "NPMplus"

    def __init__(
        self, coordinator: NPMplusDataUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry, "update")
        self.entity_id = "update.npmplus"

    @property
    def installed_version(self) -> str | None:
        return release_of(self.coordinator.data.server_version)

    @property
    def latest_version(self) -> str | None:
        return self.coordinator.data.latest_version

    @property
    def release_url(self) -> str:
        latest = self.latest_version
        return f"{RELEASES_URL}/tag/{latest}" if latest else RELEASES_URL
