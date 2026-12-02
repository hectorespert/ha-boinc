"""Test the BOINC sensors."""

from datetime import timedelta
from typing import Any
from unittest.mock import MagicMock

from aioboinc import (
    ActiveTaskState,
    BOINCAuthError,
    BOINCConnectionError,
    SchedulerState,
    SuspendReason,
)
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


@pytest.mark.parametrize(
    ("updates", "expected"),
    [
        pytest.param(
            {"cc_status": {"task_suspend_reason": SuspendReason.USER_ACTIVE}},
            "0",
            id="computing_suspended",
        ),
        pytest.param(
            {"result": {"suspended_via_gui": True}}, "1", id="task_suspended_via_gui"
        ),
        pytest.param(
            {"result": {"project_suspended_via_gui": True}},
            "1",
            id="project_suspended_via_gui",
        ),
        pytest.param(
            {"active_task": {"scheduler_state": SchedulerState.PREEMPTED}},
            "1",
            id="preempted",
        ),
        pytest.param(
            {"active_task": {"active_task_state": ActiveTaskState.SUSPENDED}},
            "1",
            id="not_executing",
        ),
    ],
)
async def test_running_tasks_not_counted(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
    updates: dict[str, dict[str, Any]],
    expected: str,
) -> None:
    """Test the tasks the BOINC Manager would not show as running are not counted.

    The result and active_task updates apply to the first of the two running
    tasks of the fixture.
    """
    result = mock_boinc_client.get_results.return_value[0]
    mock_boinc_client.get_cc_status.return_value.update(updates.get("cc_status", {}))
    result.update(updates.get("result", {}))
    result["active_task"].update(updates.get("active_task", {}))
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get(RUNNING_TASKS_ENTITY_ID).state == expected
