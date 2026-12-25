"""Button entities for NPMplus proxy, 404 and redirection hosts."""

from __future__ import annotations

import logging

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import NPMplusApiError
from .const import PREFIX_DEAD_HOST, PREFIX_PROXY, PREFIX_REDIRECTION_HOST
from .coordinator import NPMplusConfigEntry, NPMplusDataUpdateCoordinator
from .entity import (
    NPMplusDeadHostEntity,
    NPMplusProxyHostEntity,
    NPMplusRedirectionHostEntity,
    unique_domain_slug,
)

_LOGGER = logging.getLogger(__name__)

# Note: these buttons deliberately do NOT expose certificate details as
# extra_state_attributes. Home Assistant drops all attributes whenever an
# entity is `unavailable` - and that's exactly when this button is
# unavailable (no cert, or a non-renewable custom cert), i.e. exactly when
# you'd want to see *why*. The certificate metadata instead lives on an
# entity that's always available: the certificate_expiration sensor for
# proxy hosts, and the enabled switch for 404/redirection hosts (which don't
# get their own per-host sensor, to avoid cluttering the shared device).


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
        entities: list[ButtonEntity] = []

        new_host_ids = set(coordinator.data.proxy_hosts) - known_host_ids
        if new_host_ids:
            known_host_ids.update(new_host_ids)
            entities.extend(
                ProxyHostRenewCertificateButton(coordinator, entry, host_id)
                for host_id in new_host_ids
            )

        new_dead_host_ids = set(coordinator.data.dead_hosts) - known_dead_host_ids
        if new_dead_host_ids:
            known_dead_host_ids.update(new_dead_host_ids)
            entities.extend(
                DeadHostRenewCertificateButton(coordinator, entry, host_id)
                for host_id in new_dead_host_ids
            )

        new_redirection_host_ids = (
            set(coordinator.data.redirection_hosts) - known_redirection_host_ids
        )
        if new_redirection_host_ids:
            known_redirection_host_ids.update(new_redirection_host_ids)
            entities.extend(
                RedirectionHostRenewCertificateButton(coordinator, entry, host_id)
                for host_id in new_redirection_host_ids
            )

        if entities:
            async_add_entities(entities)

    _add_new_entities()
    entry.async_on_unload(coordinator.async_add_listener(_add_new_entities))


class ProxyHostRenewCertificateButton(NPMplusProxyHostEntity, ButtonEntity):
    """Force-renew the certificate assigned to a proxy host."""

    _attr_translation_key = "proxy_renew_certificate"
    _attr_icon = "mdi:certificate-outline"

    def __init__(
        self,
        coordinator: NPMplusDataUpdateCoordinator,
        entry: ConfigEntry,
        host_id: int,
    ) -> None:
        super().__init__(coordinator, entry, host_id, "renew_certificate")
        domain_slug = unique_domain_slug(coordinator.data.proxy_hosts, host_id)
        self.entity_id = f"button.{PREFIX_PROXY}_{domain_slug}_renew_certificate"

    @property
    def available(self) -> bool:
        host = self.proxy_host
        return (
            super().available
            and host is not None
            and host.certificate_id is not None
            and host.certificate_renewable
        )

    async def async_press(self) -> None:
        host = self.proxy_host
        if host is None or host.certificate_id is None:
            raise HomeAssistantError(
                "This proxy host has no certificate assigned, nothing to renew."
            )
        if not host.certificate_renewable:
            raise HomeAssistantError(
                "This host uses a custom (non-Let's Encrypt) certificate, "
                "which cannot be renewed through the API."
            )
        try:
            await self.coordinator.client.async_renew_certificate(host.certificate_id)
        except NPMplusApiError as err:
            raise HomeAssistantError(f"Could not renew certificate: {err}") from err
        await self.coordinator.async_request_refresh()


class DeadHostRenewCertificateButton(NPMplusDeadHostEntity, ButtonEntity):
    """Force-renew the certificate assigned to a 404 ("dead") host."""

    _attr_translation_key = "dead_host_renew_certificate"
    _attr_icon = "mdi:certificate-outline"

    def __init__(
        self,
        coordinator: NPMplusDataUpdateCoordinator,
        entry: ConfigEntry,
        host_id: int,
    ) -> None:
        super().__init__(coordinator, entry, host_id, "renew_certificate")
        domain_slug = unique_domain_slug(coordinator.data.dead_hosts, host_id)
        self.entity_id = f"button.{PREFIX_DEAD_HOST}_{domain_slug}_renew_certificate"

    @property
    def available(self) -> bool:
        host = self.dead_host
        return (
            super().available
            and host is not None
            and host.certificate_id is not None
            and host.certificate_renewable
        )

    async def async_press(self) -> None:
        host = self.dead_host
        if host is None or host.certificate_id is None:
            raise HomeAssistantError(
                "This 404 host has no certificate assigned, nothing to renew."
            )
        if not host.certificate_renewable:
            raise HomeAssistantError(
                "This host uses a custom (non-Let's Encrypt) certificate, "
                "which cannot be renewed through the API."
            )
        try:
            await self.coordinator.client.async_renew_certificate(host.certificate_id)
        except NPMplusApiError as err:
            raise HomeAssistantError(f"Could not renew certificate: {err}") from err
        await self.coordinator.async_request_refresh()


class RedirectionHostRenewCertificateButton(NPMplusRedirectionHostEntity, ButtonEntity):
    """Force-renew the certificate assigned to a redirection host."""

    _attr_translation_key = "redirection_host_renew_certificate"
    _attr_icon = "mdi:certificate-outline"

    def __init__(
        self,
        coordinator: NPMplusDataUpdateCoordinator,
        entry: ConfigEntry,
        host_id: int,
    ) -> None:
        super().__init__(coordinator, entry, host_id, "renew_certificate")
        domain_slug = unique_domain_slug(coordinator.data.redirection_hosts, host_id)
        self.entity_id = (
            f"button.{PREFIX_REDIRECTION_HOST}_{domain_slug}_renew_certificate"
        )

    @property
    def available(self) -> bool:
        host = self.redirection_host
        return (
            super().available
            and host is not None
            and host.certificate_id is not None
            and host.certificate_renewable
        )

    async def async_press(self) -> None:
        host = self.redirection_host
        if host is None or host.certificate_id is None:
            raise HomeAssistantError(
                "This redirection host has no certificate assigned, nothing to renew."
            )
        if not host.certificate_renewable:
            raise HomeAssistantError(
                "This host uses a custom (non-Let's Encrypt) certificate, "
                "which cannot be renewed through the API."
            )
        try:
            await self.coordinator.client.async_renew_certificate(host.certificate_id)
        except NPMplusApiError as err:
            raise HomeAssistantError(f"Could not renew certificate: {err}") from err
        await self.coordinator.async_request_refresh()
