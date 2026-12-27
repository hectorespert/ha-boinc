"""The BOINC integration."""

from aioboinc import RPCClient

from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, Platform
from homeassistant.core import HomeAssistant

from .coordinator import BoincConfigEntry, BoincCoordinator

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.UPDATE,
]


async def async_setup_entry(hass: HomeAssistant, entry: BoincConfigEntry) -> bool:
    """Set up BOINC from a config entry."""
    client = RPCClient(
        entry.data[CONF_HOST], entry.data[CONF_PASSWORD], entry.data[CONF_PORT]
    )
    entry.async_on_unload(client.close)
    coordinator = BoincCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: BoincConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
