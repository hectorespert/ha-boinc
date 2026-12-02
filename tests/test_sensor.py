"""Test the BOINC sensors."""

from datetime import timedelta
from unittest.mock import MagicMock

from aioboinc import BOINCAuthError, BOINCConnectionError
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    snapshot_platform,
)
from syrupy.assertion import SnapshotAssertion

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

RUNNING_TASKS_ENTITY_ID = "sensor.cruncher_running_tasks"


async def test_sensors(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
    init_integration: MockConfigEntry,
) -> None:
    """Test the BOINC sensors."""
    await snapshot_platform(hass, entity_registry, snapshot, init_integration.entry_id)


@pytest.mark.usefixtures("init_integration")
async def test_sensors_unavailable(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_boinc_client: MagicMock,
) -> None:
    """Test the sensors become unavailable when the BOINC client fails, and recover."""
    mock_boinc_client.get_results.side_effect = BOINCConnectionError
    freezer.tick(timedelta(seconds=60))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert hass.states.get(RUNNING_TASKS_ENTITY_ID).state == STATE_UNAVAILABLE

    mock_boinc_client.get_results.side_effect = None
    freezer.tick(timedelta(seconds=60))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert hass.states.get(RUNNING_TASKS_ENTITY_ID).state == "2"


async def test_sensors_auth_failed(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_boinc_client: MagicMock,
    init_integration: MockConfigEntry,
) -> None:
    """Test a rejected password makes the sensors unavailable and starts reauth."""
    mock_boinc_client.connected = False
    mock_boinc_client.authorize.side_effect = BOINCAuthError
    freezer.tick(timedelta(seconds=60))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert hass.states.get(RUNNING_TASKS_ENTITY_ID).state == STATE_UNAVAILABLE

    flows = hass.config_entries.flow.async_progress()
    assert len(flows) == 1
    assert flows[0]["step_id"] == "reauth_confirm"
    assert flows[0]["context"]["entry_id"] == init_integration.entry_id

    # The coordinator stops polling until the password is fixed
    freezer.tick(timedelta(seconds=60))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert mock_boinc_client.authorize.call_count == 2


@pytest.mark.usefixtures("init_integration")
async def test_reconnect(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_boinc_client: MagicMock,
) -> None:
    """Test an update connects and authorizes again after the connection dropped."""
    mock_boinc_client.connected = False
    freezer.tick(timedelta(seconds=60))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert mock_boinc_client.connect.call_count == 2
    assert mock_boinc_client.authorize.call_count == 2
    assert hass.states.get(RUNNING_TASKS_ENTITY_ID).state == "2"
