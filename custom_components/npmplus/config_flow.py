"""Config flow for the NPMplus integration."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
import voluptuous as vol

from .api import (
    NPMplusApiError,
    NPMplusAuthError,
    NPMplusClient,
    NPMplusPermissionError,
    NPMplusRateLimitError,
    NPMplusTwoFactorError,
    async_create_session,
)
from .const import (
    CONF_SCAN_INTERVAL,
    CONF_VERIFY_SSL,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_VERIFY_SSL,
    DOMAIN,
    MIN_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)


def _normalize_host(raw: str) -> str:
    """Strip scheme, path and an accidentally-included port from the host field.

    Accepts plain hosts/IPs as well as things users commonly paste in by
    mistake, e.g. "https://example.com", "example.com/", "example.com:81",
    and IPv6 literals such as "2001:db8::1", "[2001:db8::1]" or
    "[2001:db8::1]:81". The result can be used in a URL.
    """
    value = raw.strip()
    if "://" in value:
        value = value.split("://", 1)[1]
    value = value.split("/", 1)[0]
    if value.startswith("["):
        closing = value.find("]")
        if closing != -1:
            return value[: closing + 1]
        return value
    if value.count(":") > 1:
        return f"[{value}]"
    value = value.split(":", 1)[0]
    return value


def _password_selector() -> TextSelector:
    return TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


def _connection_schema(defaults: dict[str, Any] | None = None) -> vol.Schema:
    defaults = defaults or {}
    return vol.Schema(
        {
            vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, "")): str,
            vol.Required(CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)): int,
            vol.Required(CONF_USERNAME, default=defaults.get(CONF_USERNAME, "")): str,
            vol.Required(CONF_PASSWORD, default=""): _password_selector(),
            vol.Required(
                CONF_VERIFY_SSL,
                default=defaults.get(CONF_VERIFY_SSL, DEFAULT_VERIFY_SSL),
            ): bool,
        }
    )


async def _validate_connection(hass, data: dict[str, Any]) -> None:
    """Raise NPMplusApiError if NPMplus cannot be used with these settings."""
    client = NPMplusClient(
        host=data[CONF_HOST],
        port=data[CONF_PORT],
        identity=data[CONF_USERNAME],
        secret=data[CONF_PASSWORD],
        verify_ssl=data[CONF_VERIFY_SSL],
        session=async_create_session(hass, data[CONF_VERIFY_SSL]),
    )
    await client.async_validate()


class NPMplusConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the initial setup, reauth, and reconfigure flows."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input[CONF_HOST] = _normalize_host(user_input[CONF_HOST])
            errors = await self._async_try_connect(user_input)
            if not errors:
                await self.async_set_unique_id(
                    f"{user_input[CONF_HOST]}:{user_input[CONF_PORT]}"
                )
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=user_input[CONF_HOST], data=user_input
                )

        return self.async_show_form(
            step_id="user", data_schema=_connection_schema(), errors=errors
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        reauth_entry = self._get_reauth_entry()

        if user_input is not None:
            data = {**reauth_entry.data, **user_input}
            errors = await self._async_try_connect(data)
            if not errors:
                return self.async_update_reload_and_abort(reauth_entry, data=data)

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_USERNAME, default=reauth_entry.data[CONF_USERNAME]
                    ): str,
                    vol.Required(CONF_PASSWORD): _password_selector(),
                }
            ),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        reconfigure_entry = self._get_reconfigure_entry()

        if user_input is not None:
            user_input[CONF_HOST] = _normalize_host(user_input[CONF_HOST])
            errors = await self._async_try_connect(user_input)
            if not errors:
                # The address may change, entities do not depend on it. It only
                # has to stay unique.
                unique_id = f"{user_input[CONF_HOST]}:{user_input[CONF_PORT]}"
                if unique_id != reconfigure_entry.unique_id:
                    await self.async_set_unique_id(unique_id)
                    self._abort_if_unique_id_configured()
                return self.async_update_reload_and_abort(
                    reconfigure_entry, unique_id=unique_id, data=user_input
                )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_connection_schema(reconfigure_entry.data),
            errors=errors,
        )

    async def _async_try_connect(self, data: dict[str, Any]) -> dict[str, str]:
        try:
            await _validate_connection(self.hass, data)
        except NPMplusTwoFactorError:
            return {"base": "two_factor"}
        except NPMplusAuthError:
            return {"base": "invalid_auth"}
        except NPMplusPermissionError:
            return {"base": "no_permission"}
        except NPMplusRateLimitError:
            return {"base": "too_many_attempts"}
        except NPMplusApiError as err:
            _LOGGER.debug("Cannot use NPMplus at %s: %s", data[CONF_HOST], err)
            return {"base": "cannot_connect"}
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Unexpected error validating NPMplus connection")
            return {"base": "unknown"}
        return {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> NPMplusOptionsFlow:
        return NPMplusOptionsFlow()


class NPMplusOptionsFlow(OptionsFlowWithReload):
    """Runtime options (polling interval) - not connection identity."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        current = self.config_entry.options.get(
            CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL
        )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_SCAN_INTERVAL, default=current): vol.All(
                        int, vol.Range(min=MIN_SCAN_INTERVAL)
                    ),
                }
            ),
        )
