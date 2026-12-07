"""Test the BOINC binary sensors."""

from unittest.mock import MagicMock, patch

from aioboinc import SuspendReason
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    snapshot_platform,
)
from syrupy.assertion import SnapshotAssertion

from homeassistant.const import STATE_OFF, STATE_ON, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

SUSPENDED_ENTITY_ID = "binary_sensor.cruncher_suspended"
GPU_SUSPENDED_ENTITY_ID = "binary_sensor.cruncher_gpu_suspended"


@pytest.mark.usefixtures("mock_boinc_client")
async def test_binary_sensors(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test the BOINC binary sensors."""
    mock_config_entry.add_to_hass(hass)
    with patch("custom_components.boinc.PLATFORMS", [Platform.BINARY_SENSOR]):
        await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()

    await snapshot_platform(hass, entity_registry, snapshot, mock_config_entry.entry_id)


async def test_no_gpu(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
) -> None:
    """Test there is no GPU suspended sensor on a computer without a GPU."""
    mock_boinc_client.get_host_info.return_value["coprocs"] = {}
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get(SUSPENDED_ENTITY_ID) is not None
    assert hass.states.get(GPU_SUSPENDED_ENTITY_ID) is None


@pytest.mark.parametrize(
    ("suspend_reasons", "expected"),
    [
        pytest.param(
            (SuspendReason.NOT_SUSPENDED, SuspendReason.NOT_SUSPENDED),
            (STATE_OFF, STATE_OFF),
            id="not_suspended",
        ),
        pytest.param(
            (SuspendReason.NOT_SUSPENDED, SuspendReason.USER_REQ),
            (STATE_OFF, STATE_ON),
            id="gpu_suspended",
        ),
        # The client doesn't update gpu_suspend_reason while computing is
        # suspended, so it may still say the GPU is not suspended
        pytest.param(
            (SuspendReason.USER_ACTIVE, SuspendReason.NOT_SUSPENDED),
            (STATE_ON, STATE_ON),
            id="computing_suspended",
        ),
    ],
)
async def test_state(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
    suspend_reasons: tuple[SuspendReason, SuspendReason],
    expected: tuple[str, str],
) -> None:
    """Test the GPU is suspended when computing is."""
    task_suspend_reason, gpu_suspend_reason = suspend_reasons
    mock_boinc_client.get_cc_status.return_value.update(
        task_suspend_reason=task_suspend_reason,
        gpu_suspend_reason=gpu_suspend_reason,
    )
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert (
        hass.states.get(SUSPENDED_ENTITY_ID).state,
        hass.states.get(GPU_SUSPENDED_ENTITY_ID).state,
    ) == expected
