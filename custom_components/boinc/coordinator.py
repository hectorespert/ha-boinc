"""Data update coordinator for the BOINC integration."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
import logging
from typing import Any, override

from aioboinc import (
    BOINCAuthError,
    BOINCError,
    CcStatus,
    HostInfo,
    Mode,
    Result,
    RPCClient,
    Version,
)

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

SCAN_INTERVAL = timedelta(seconds=60)

type BoincConfigEntry = ConfigEntry[BoincCoordinator]


@dataclass
class BoincData:
    """State of a BOINC client."""

    cc_status: CcStatus
    results: list[Result]

    @property
    def suspend_reason(self) -> int:
        """Return why the BOINC client doesn't compute, or NOT_SUSPENDED.

        The client reports CPU_THROTTLE, the pauses of a CPU time limit, as
        NOT_SUSPENDED (handle_get_cc_status() in client/gui_rpc_server_ops.cpp).
        """
        return self.cc_status["task_suspend_reason"]

    @property
    def gpu_suspend_reason(self) -> int:
        """Return why the BOINC client doesn't use the GPU, or NOT_SUSPENDED.

        The client only updates gpu_suspend_reason while computing isn't
        suspended (check_suspend_processing() in client/cs_prefs.cpp), so the
        reason computing is suspended goes first, as in result_description() in
        clientgui/MainDocument.cpp.
        """
        return (
            self.cc_status["task_suspend_reason"]
            or self.cc_status["gpu_suspend_reason"]
        )


class BoincCoordinator(DataUpdateCoordinator[BoincData]):
    """Poll a BOINC client."""

    config_entry: BoincConfigEntry
    host_info: HostInfo
    # Read once, so a BOINC upgrade shows after the entry reloads
    version: Version

    def __init__(
        self, hass: HomeAssistant, entry: BoincConfigEntry, client: RPCClient
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=entry.title,
            update_interval=SCAN_INTERVAL,
        )
        self.client = client

    async def _async_connect(self) -> None:
        """Connect and authorize, unless the connection is still up."""
        if not self.client.connected:
            await self.client.connect()
            await self.client.authorize()

    @override
    async def _async_setup(self) -> None:
        try:
            await self._async_connect()
            self.host_info = await self.client.get_host_info()
            self.version = await self.client.exchange_versions()
        except BOINCAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from err
        except BOINCError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="cannot_connect"
            ) from err

    @override
    async def _async_update_data(self) -> BoincData:
        try:
            await self._async_connect()
            cc_status = await self.client.get_cc_status()
            results = await self.client.get_results()
        except BOINCAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from err
        except BOINCError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="cannot_connect"
            ) from err
        return BoincData(cc_status=cc_status, results=results)

    async def async_set_mode(
        self,
        set_mode_fn: Callable[[RPCClient, Mode], Awaitable[Any]],
        mode: Mode,
    ) -> None:
        """Set a mode of the BOINC client, and refresh its state.

        set_mode_fn is a mode setter of the client, such as set_run_mode. A
        rejected password starts the reauth flow at once, rather than at the
        next update.
        """
        try:
            await self._async_connect()
            await set_mode_fn(self.client, mode)
        except BOINCAuthError as err:
            self.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from err
        except BOINCError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="cannot_connect"
            ) from err
        await self.async_request_refresh()
