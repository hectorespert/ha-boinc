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
from homeassistant.helpers.service_info.hassio import HassioServiceInfo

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

# The password is optional, so that the current one is kept without showing it
STEP_RECONFIGURE_DATA_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_HOST): str,
        probatio.Required(CONF_PORT): probatio.Port(),
        probatio.Optional(CONF_PASSWORD): PASSWORD_SELECTOR,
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

    _discovered_data: dict[str, Any]
    _discovered_title: str
    _addon_name: str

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
    async def async_step_hassio(
        self, discovery_info: HassioServiceInfo
    ) -> ConfigFlowResult:
        """Handle a BOINC client announced by the BOINC app.

        The app sends its hostname, port and GUI RPC password. When the client
        is already set up, its entry takes them, so a new password in the app
        reaches the integration without a reauth.
        """
        config = discovery_info.config
        data = {
            CONF_HOST: config[CONF_HOST],
            CONF_PORT: config[CONF_PORT],
            CONF_PASSWORD: config[CONF_PASSWORD],
        }
        errors: dict[str, str] = {}
        host_info = await _async_get_host_info(
            data[CONF_HOST], data[CONF_PORT], data[CONF_PASSWORD], errors
        )
        if host_info is None:
            return self.async_abort(reason=errors["base"])

        await self.async_set_unique_id(host_info["host_cpid"])
        self._abort_if_unique_id_configured(updates=data)

        self._discovered_data = data
        self._discovered_title = host_info["domain_name"]
        self._addon_name = discovery_info.name
        return await self.async_step_hassio_confirm()

    async def async_step_hassio_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm setting up the BOINC client of the BOINC app."""
        if user_input is not None:
            return self.async_create_entry(
                title=self._discovered_title, data=self._discovered_data
            )

        self._set_confirm_only()
        return self.async_show_form(
            step_id="hassio_confirm",
            description_placeholders={"addon": self._addon_name},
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

    @override
    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the host, port or password of the BOINC client.

        The entry keeps its computer: another BOINC client at the new address
        aborts the flow.
        """
        errors: dict[str, str] = {}
        reconfigure_entry = self._get_reconfigure_entry()
        if user_input is not None:
            data = {
                CONF_HOST: user_input[CONF_HOST],
                CONF_PORT: user_input[CONF_PORT],
                CONF_PASSWORD: user_input.get(CONF_PASSWORD)
                or reconfigure_entry.data[CONF_PASSWORD],
            }
            host_info = await _async_get_host_info(
                data[CONF_HOST], data[CONF_PORT], data[CONF_PASSWORD], errors
            )
            if host_info is not None:
                await self.async_set_unique_id(host_info["host_cpid"])
                self._abort_if_unique_id_mismatch()
                return self.async_update_reload_and_abort(
                    reconfigure_entry, data_updates=data
                )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                STEP_RECONFIGURE_DATA_SCHEMA,
                user_input
                or {
                    CONF_HOST: reconfigure_entry.data[CONF_HOST],
                    CONF_PORT: reconfigure_entry.data[CONF_PORT],
                },
            ),
            errors=errors,
        )
