"""Test the BOINC integration setup."""

from datetime import timedelta
from unittest.mock import MagicMock, patch

from aioboinc import BOINCAuthError, BOINCConnectionError
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from syrupy.assertion import SnapshotAssertion

from custom_components.boinc.const import DOMAIN
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .conftest import HOST_CPID

GPU_COMPUTING_ENTITY_ID = "switch.cruncher_gpu_computing"


async def test_device_info(
    device_registry: dr.DeviceRegistry,
    snapshot: SnapshotAssertion,
    init_integration: MockConfigEntry,
) -> None:
    """Test the device of a BOINC client."""
    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, HOST_CPID), init_integration.entry_id
    )

    assert device == snapshot


async def test_device_info_no_cpu_model(
    hass: HomeAssistant,
    device_registry: dr.DeviceRegistry,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
) -> None:
    """Test the device has no hardware version when BOINC doesn't know the CPU."""
    mock_boinc_client.get_host_info.return_value["p_model"] = ""
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, HOST_CPID), mock_config_entry.entry_id
    )

    assert device is not None
    assert device.hw_version is None


async def test_load_unload_entry(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    mock_boinc_client: MagicMock,
) -> None:
    """Test loading and unloading the config entry."""
    assert init_integration.state is ConfigEntryState.LOADED
    mock_boinc_client.connect.assert_called_once()
    mock_boinc_client.authorize.assert_called_once()

    await hass.config_entries.async_unload(init_integration.entry_id)
    await hass.async_block_till_done()

    assert init_integration.state is ConfigEntryState.NOT_LOADED
    mock_boinc_client.close.assert_called_once()


@pytest.mark.parametrize(
    ("method", "side_effect"),
    [
        pytest.param("connect", BOINCConnectionError, id="cannot_connect"),
        pytest.param("get_host_info", BOINCConnectionError, id="host_info"),
        pytest.param("exchange_versions", BOINCConnectionError, id="version"),
        pytest.param("get_results", BOINCConnectionError, id="update_cannot_connect"),
    ],
)
async def test_setup_retry(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
    method: str,
    side_effect: type[Exception],
) -> None:
    """Test the config entry is retried when the BOINC client fails."""
    getattr(mock_boinc_client, method).side_effect = side_effect
    mock_config_entry.add_to_hass(hass)

    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY
    mock_boinc_client.close.assert_called_once()


@pytest.mark.parametrize(
    "method",
    [
        pytest.param("authorize", id="setup"),
        pytest.param("get_cc_status", id="update"),
    ],
)
async def test_setup_auth_failed(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
    method: str,
) -> None:
    """Test a rejected password fails the setup and starts a reauth flow."""
    getattr(mock_boinc_client, method).side_effect = BOINCAuthError
    mock_config_entry.add_to_hass(hass)

    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.SETUP_ERROR
    mock_boinc_client.close.assert_called_once()

    flows = hass.config_entries.flow.async_progress()
    assert len(flows) == 1
    assert flows[0]["step_id"] == "reauth_confirm"
    assert flows[0]["context"]["source"] == SOURCE_REAUTH
    assert flows[0]["context"]["entry_id"] == mock_config_entry.entry_id


async def _async_reconnect(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_boinc_client: MagicMock,
) -> None:
    """Drop the connection, as a restart of the BOINC client does, and update."""
    mock_boinc_client.connected = False
    freezer.tick(timedelta(seconds=60))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def test_reconnect_updates_device(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    device_registry: dr.DeviceRegistry,
    mock_boinc_client: MagicMock,
    init_integration: MockConfigEntry,
) -> None:
    """Test a new connection reads the version and CPU again, without a reload.

    The BOINC client restarts when it is upgraded, so the connection drops.
    """
    mock_boinc_client.exchange_versions.return_value = {
        "major": 8,
        "minor": 2,
        "release": 5,
    }
    # aioboinc returns a new dict for each reply
    mock_boinc_client.get_host_info.return_value = {
        **mock_boinc_client.get_host_info.return_value,
        "p_model": "AMD Ryzen 7 7700",
    }

    with patch.object(hass.config_entries, "async_schedule_reload") as mock_reload:
        await _async_reconnect(hass, freezer, mock_boinc_client)

    mock_reload.assert_not_called()
    assert mock_boinc_client.exchange_versions.call_count == 2
    device = device_registry.async_get_device_by_identifier(
        (DOMAIN, HOST_CPID), init_integration.entry_id
    )
    assert device is not None
    assert device.sw_version == "8.2.5"
    assert device.hw_version == "AMD Ryzen 7 7700"


async def test_reconnect_finds_gpu(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
) -> None:
    """Test the GPU entities appear when the BOINC client finds a GPU.

    BOINC looks for GPUs when it starts, so it finds a new one after a restart.
    """
    host_info = mock_boinc_client.get_host_info.return_value
    mock_boinc_client.get_host_info.return_value = {**host_info, "coprocs": {}}
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(GPU_COMPUTING_ENTITY_ID) is None

    mock_boinc_client.get_host_info.return_value = host_info
    await _async_reconnect(hass, freezer, mock_boinc_client)

    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert hass.states.get(GPU_COMPUTING_ENTITY_ID) is not None


async def test_reconnect_loses_gpu(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_boinc_client: MagicMock,
    init_integration: MockConfigEntry,
) -> None:
    """Test the GPU entities become unavailable when the BOINC client has no GPU.

    Home Assistant keeps their registry entries, so they come back with their
    history if BOINC finds the GPU again.
    """
    assert hass.states.get(GPU_COMPUTING_ENTITY_ID) is not None

    mock_boinc_client.get_host_info.return_value = {
        **mock_boinc_client.get_host_info.return_value,
        "coprocs": {},
    }
    await _async_reconnect(hass, freezer, mock_boinc_client)

    assert init_integration.state is ConfigEntryState.LOADED
    state = hass.states.get(GPU_COMPUTING_ENTITY_ID)
    assert state is not None
    assert state.state == STATE_UNAVAILABLE
    assert state.attributes["restored"] is True
