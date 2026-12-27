"""Data update coordinator for the BOINC integration."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
import logging
from typing import TYPE_CHECKING, Any, override

from aioboinc import (
    BOINCAuthError,
    BOINCError,
    CcStatus,
    HostInfo,
    Mode,
    NewerVersion,
    Result,
    RPCClient,
    SuspendReason,
    Version,
)

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

SCAN_INTERVAL = timedelta(seconds=60)
# Each check makes the BOINC client ask the BOINC website, and post its notice
# of a new version again. The client checks every 14 days on its own.
NEWER_VERSION_INTERVAL = timedelta(days=1)
# The client answers once the BOINC website has, and waits up to 120 s to
# connect to it (CURLOPT_CONNECTTIMEOUT in client/http_curl.cpp)
NEWER_VERSION_TIMEOUT = 180

type BoincConfigEntry = ConfigEntry[BoincCoordinator]


def has_gpu(host_info: HostInfo) -> bool:
    """Return whether the BOINC client found a GPU.

    The BOINC Manager shows the GPU modes only then.
    """
    return bool(host_info.get("coprocs"))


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
    # Read again on every new connection, which may reach a BOINC client that
    # restarted: upgraded, or with a GPU it found
    host_info: HostInfo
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
        self.newer_version = BoincNewerVersionCoordinator(hass, entry, self)

    @property
    def sw_version(self) -> str:
        """Return the version of the BOINC client, such as 8.2.4."""
        version = self.version
        return f"{version['major']}.{version['minor']}.{version['release']}"

    @property
    def hw_version(self) -> str | None:
        """Return the CPU of the computer, or None if BOINC doesn't know it."""
        return self.host_info.get("p_model") or None

    async def _async_connect(self) -> bool:
        """Connect and authorize, unless the connection is still up.

        Return whether it opened a new connection.
        """
        if self.client.connected:
            return False
        await self.client.connect()
        await self.client.authorize()
        return True

    async def _async_read_client_info(self) -> None:
        """Read the host info and the version of the BOINC client."""
        self.host_info = await self.client.get_host_info()
        self.version = await self.client.exchange_versions()

    async def _async_reconnect(self) -> None:
        """Connect and authorize again if the connection is down.

        The BOINC client may have restarted, upgraded or with a GPU it found,
        so a new connection reads its host info and version again.
        """
        if not await self._async_connect():
            return
        had_gpu = has_gpu(self.host_info)
        await self._async_read_client_info()
        self._async_client_info_changed(had_gpu)

    @callback
    def _async_client_info_changed(self, had_gpu: bool) -> None:
        """Apply the host info and version read again on a new connection.

        The GPU entities exist only with a GPU, so finding one or losing it
        reloads the entry. Otherwise the device takes the version and CPU.
        """
        if has_gpu(self.host_info) != had_gpu:
            self.hass.config_entries.async_schedule_reload(self.config_entry.entry_id)
            return
        unique_id = self.config_entry.unique_id
        if TYPE_CHECKING:
            assert unique_id is not None
        dr.async_get(self.hass).async_get_or_create(
            config_entry_id=self.config_entry.entry_id,
            identifiers={(DOMAIN, unique_id)},
            sw_version=self.sw_version,
            hw_version=self.hw_version,
        )

    @override
    async def _async_setup(self) -> None:
        try:
            await self._async_connect()
            await self._async_read_client_info()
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
            await self._async_reconnect()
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
            await self._async_reconnect()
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


class BoincNewerVersionCoordinator(DataUpdateCoordinator[NewerVersion | None]):
    """Check for a newer version of the BOINC client once a day.

    get_newer_version makes the BOINC client ask the BOINC website, and it
    answers only once the website has (handle_get_newer_version() in
    client/gui_rpc_server_ops.cpp). So the check opens a connection of its own,
    with a longer timeout, and the updates on the other one go on meanwhile.
    The data is None until the first check.
    """

    config_entry: BoincConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: BoincConfigEntry,
        coordinator: BoincCoordinator,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{entry.title} newer version",
            update_interval=NEWER_VERSION_INTERVAL,
        )
        self.coordinator = coordinator

    @override
    async def _async_update_data(self) -> NewerVersion | None:
        # The client asks the website even with its network suspended, which
        # the user may have done to save data. Its own check runs only once a
        # scheduler request finds the network (SCHEDULER_OP::init_op_project()
        # in client/scheduler_op.cpp), so keep what the last check found.
        if (
            self.coordinator.data.cc_status["network_suspend_reason"]
            != SuspendReason.NOT_SUSPENDED
        ):
            return self.data
        entry = self.config_entry
        try:
            async with RPCClient(
                entry.data[CONF_HOST],
                entry.data[CONF_PASSWORD],
                entry.data[CONF_PORT],
                NEWER_VERSION_TIMEOUT,
            ) as client:
                await client.authorize()
                return await client.get_newer_version()
        except BOINCAuthError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from err
        except BOINCError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="cannot_connect"
            ) from err
