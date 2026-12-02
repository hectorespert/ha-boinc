"""Config flow for the BOINC integration."""

from collections.abc import Mapping
import logging
from typing import Any, override

from aioboinc import BOINCAuthError, BOINCError, HostInfo, RPCClient
import probatio

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import DEFAULT_PORT, DOMAIN

_LOGGER = logging.getLogger(__name__)

PASSWORD_SELECTOR = TextSelector(
    TextSelectorConfig(
        type=TextSelectorType.PASSWORD,
        autocomplete="current-password",
    )
)

STEP_USER_DATA_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_HOST): str,
        probatio.Required(CONF_PORT, default=DEFAULT_PORT): probatio.Port(),
        probatio.Required(CONF_PASSWORD): PASSWORD_SELECTOR,
    }
)

STEP_REAUTH_DATA_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_PASSWORD): PASSWORD_SELECTOR,
    }
)


async def _async_get_host_info(
    host: str, port: int, password: str, errors: dict[str, str]
) -> HostInfo | None:
    """Authorize with a BOINC client and return its host info.

    On failure, add the error to errors and return None.
    """
    try:
        async with RPCClient(host, password, port) as client:
            await client.authorize()
            return await client.get_host_info()
    except BOINCAuthError:
        errors["base"] = "invalid_auth"
    except BOINCError:
        errors["base"] = "cannot_connect"
    except Exception:
        _LOGGER.exception("Unexpected exception")
        errors["base"] = "unknown"
    return None


class BoincConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for BOINC."""

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._async_abort_entries_match(
                {CONF_HOST: user_input[CONF_HOST], CONF_PORT: user_input[CONF_PORT]}
            )
            host_info = await _async_get_host_info(
                user_input[CONF_HOST],
                user_input[CONF_PORT],
                user_input[CONF_PASSWORD],
                errors,
            )
            if host_info is not None:
                await self.async_set_unique_id(host_info["host_cpid"])
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=host_info["domain_name"], data=user_input
                )

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                STEP_USER_DATA_SCHEMA, user_input
            ),
            errors=errors,
        )

    @override
    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle the BOINC client rejecting the password."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the new GUI RPC password."""
        errors: dict[str, str] = {}
        reauth_entry = self._get_reauth_entry()
        if user_input is not None:
            host_info = await _async_get_host_info(
                reauth_entry.data[CONF_HOST],
                reauth_entry.data[CONF_PORT],
                user_input[CONF_PASSWORD],
                errors,
            )
            if host_info is not None:
                await self.async_set_unique_id(host_info["host_cpid"])
                self._abort_if_unique_id_mismatch()
                return self.async_update_reload_and_abort(
                    reauth_entry, data_updates=user_input
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=STEP_REAUTH_DATA_SCHEMA,
            description_placeholders={
                "host": reauth_entry.data[CONF_HOST],
                "port": str(reauth_entry.data[CONF_PORT]),
            },
            errors=errors,
        )
