"""Test the BOINC sensors."""

from datetime import timedelta
from typing import Any
from unittest.mock import MagicMock, patch

from aioboinc import (
    ActiveTaskState,
    BOINCAuthError,
    BOINCConnectionError,
    ResultState,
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

from homeassistant.const import STATE_UNAVAILABLE, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

RUNNING_TASKS_ENTITY_ID = "sensor.cruncher_running_tasks"


@pytest.mark.usefixtures("mock_boinc_client")
async def test_sensors(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test the BOINC sensors."""
    mock_config_entry.add_to_hass(hass)
    with patch("custom_components.boinc.PLATFORMS", [Platform.SENSOR]):
        await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()

    await snapshot_platform(hass, entity_registry, snapshot, mock_config_entry.entry_id)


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


WAITING_TASKS_ENTITY_ID = "sensor.cruncher_waiting_tasks"
SUSPENDED_TASKS_ENTITY_ID = "sensor.cruncher_suspended_tasks"
READY_TO_REPORT_TASKS_ENTITY_ID = "sensor.cruncher_tasks_ready_to_report"
COMPUTE_ERROR_TASKS_ENTITY_ID = "sensor.cruncher_tasks_with_computation_errors"
ABORTED_TASKS_ENTITY_ID = "sensor.cruncher_aborted_tasks"

GPU_RESOURCES = "1 CPU + 1 NVIDIA GPU"

RUNNING = {
    "active_task_state": ActiveTaskState.EXECUTING,
    "scheduler_state": SchedulerState.SCHEDULED,
}


@pytest.mark.parametrize(
    ("updates", "expected"),
    [
        pytest.param({}, ("0", "1", "0"), id="ready_to_start"),
        pytest.param(
            {
                "active_task": {
                    "active_task_state": ActiveTaskState.SUSPENDED,
                    "scheduler_state": SchedulerState.PREEMPTED,
                }
            },
            ("0", "1", "0"),
            id="waiting_to_run",
        ),
        pytest.param({"active_task": RUNNING}, ("1", "0", "0"), id="running"),
        pytest.param(
            {"result": {"suspended_via_gui": True}},
            ("0", "0", "1"),
            id="task_suspended",
        ),
        pytest.param(
            {"result": {"project_suspended_via_gui": True}},
            ("0", "0", "1"),
            id="project_suspended",
        ),
        pytest.param(
            {"cc_status": {"task_suspend_reason": SuspendReason.USER_ACTIVE}},
            ("0", "0", "1"),
            id="computing_suspended",
        ),
        pytest.param(
            {
                "cc_status": {"task_suspend_reason": SuspendReason.USER_ACTIVE},
                "active_task": RUNNING,
            },
            ("0", "0", "1"),
            id="computing_suspended_nci_task_executing",
        ),
        pytest.param(
            {
                "cc_status": {"gpu_suspend_reason": SuspendReason.USER_ACTIVE},
                "result": {"resources": GPU_RESOURCES},
            },
            ("0", "0", "1"),
            id="gpu_suspended_gpu_task",
        ),
        pytest.param(
            {
                "cc_status": {"gpu_suspend_reason": SuspendReason.USER_ACTIVE},
                "result": {"resources": GPU_RESOURCES},
                "active_task": RUNNING,
            },
            ("1", "0", "0"),
            id="gpu_suspended_gpu_task_still_running",
        ),
        pytest.param(
            {"cc_status": {"gpu_suspend_reason": SuspendReason.USER_ACTIVE}},
            ("0", "1", "0"),
            id="gpu_suspended_cpu_task",
        ),
        pytest.param(
            {"result": {"state": ResultState.FILES_DOWNLOADING}},
            ("0", "0", "0"),
            id="downloading",
        ),
        pytest.param(
            {
                "cc_status": {"task_suspend_reason": SuspendReason.USER_ACTIVE},
                "result": {"state": ResultState.FILES_DOWNLOADING},
            },
            ("0", "0", "0"),
            id="computing_suspended_downloading",
        ),
        pytest.param(
            {"result": {"state": ResultState.FILES_UPLOADED, "ready_to_report": True}},
            ("0", "0", "0"),
            id="ready_to_report",
        ),
    ],
)
async def test_task_counts(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
    updates: dict[str, dict[str, Any]],
    expected: tuple[str, str, str],
) -> None:
    """Test a task counts as running, waiting, suspended, or none of them."""
    result: dict[str, Any] = {
        "name": "task",
        "project_url": "https://einsteinathome.org/",
        "state": ResultState.FILES_DOWNLOADED,
        "ready_to_report": False,
        "suspended_via_gui": False,
        "project_suspended_via_gui": False,
        "got_server_ack": False,
        **updates.get("result", {}),
    }
    if "active_task" in updates:
        result["active_task"] = {"fraction_done": 0.5, **updates["active_task"]}
    mock_boinc_client.get_results.return_value = [result]
    mock_boinc_client.get_cc_status.return_value.update(updates.get("cc_status", {}))
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert (
        hass.states.get(RUNNING_TASKS_ENTITY_ID).state,
        hass.states.get(WAITING_TASKS_ENTITY_ID).state,
        hass.states.get(SUSPENDED_TASKS_ENTITY_ID).state,
    ) == expected


@pytest.mark.parametrize(
    ("updates", "expected"),
    [
        pytest.param({}, "1", id="ready_to_report"),
        pytest.param(
            {"state": ResultState.UPLOAD_FAILED}, "1", id="upload_failed_state"
        ),
        pytest.param({"got_server_ack": True}, "0", id="acknowledged"),
        pytest.param(
            {"state": ResultState.FILES_UPLOADING, "ready_to_report": False},
            "0",
            id="uploading",
        ),
        pytest.param({"state": ResultState.FILES_UPLOADING}, "0", id="upload_failed"),
        pytest.param({"state": ResultState.COMPUTE_ERROR}, "0", id="compute_error"),
        pytest.param({"state": ResultState.ABORTED}, "0", id="aborted"),
        pytest.param(
            {"state": ResultState.FILES_DOWNLOADED, "ready_to_report": False},
            "0",
            id="downloaded",
        ),
    ],
)
async def test_ready_to_report_tasks(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
    updates: dict[str, Any],
    expected: str,
) -> None:
    """Test a task counts as ready to report as the BOINC Manager shows it."""
    mock_boinc_client.get_results.return_value = [
        {
            "name": "task",
            "project_url": "https://einsteinathome.org/",
            "state": ResultState.FILES_UPLOADED,
            "ready_to_report": True,
            "suspended_via_gui": False,
            "project_suspended_via_gui": False,
            "got_server_ack": False,
            **updates,
        }
    ]
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get(READY_TO_REPORT_TASKS_ENTITY_ID).state == expected


@pytest.mark.parametrize(
    ("updates", "expected"),
    [
        pytest.param({}, "1", id="compute_error"),
        pytest.param({"got_server_ack": True}, "1", id="acknowledged"),
        pytest.param({"state": ResultState.FILES_UPLOADED}, "0", id="ready_to_report"),
        pytest.param({"state": ResultState.FILES_UPLOADING}, "0", id="upload_failed"),
        pytest.param(
            {"state": ResultState.FILES_DOWNLOADING}, "0", id="download_failed"
        ),
        pytest.param({"state": ResultState.ABORTED}, "0", id="aborted"),
    ],
)
async def test_compute_error_tasks(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
    updates: dict[str, Any],
    expected: str,
) -> None:
    """Test a task counts as a computation error as the BOINC Manager shows it."""
    mock_boinc_client.get_results.return_value = [
        {
            "name": "task",
            "project_url": "https://einsteinathome.org/",
            "state": ResultState.COMPUTE_ERROR,
            "ready_to_report": True,
            "suspended_via_gui": False,
            "project_suspended_via_gui": False,
            "got_server_ack": False,
            **updates,
        }
    ]
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get(COMPUTE_ERROR_TASKS_ENTITY_ID).state == expected


@pytest.mark.parametrize(
    ("updates", "expected"),
    [
        pytest.param({}, "1", id="aborted"),
        pytest.param({"got_server_ack": True}, "1", id="acknowledged"),
        pytest.param({"state": ResultState.COMPUTE_ERROR}, "0", id="compute_error"),
        pytest.param({"state": ResultState.FILES_UPLOADED}, "0", id="ready_to_report"),
        pytest.param({"state": ResultState.FILES_UPLOADING}, "0", id="upload_failed"),
    ],
)
async def test_aborted_tasks(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_boinc_client: MagicMock,
    updates: dict[str, Any],
    expected: str,
) -> None:
    """Test a task counts as aborted as the BOINC Manager shows it."""
    mock_boinc_client.get_results.return_value = [
        {
            "name": "task",
            "project_url": "https://einsteinathome.org/",
            "state": ResultState.ABORTED,
            "ready_to_report": True,
            "suspended_via_gui": False,
            "project_suspended_via_gui": False,
            "got_server_ack": False,
            **updates,
        }
    ]
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get(ABORTED_TASKS_ENTITY_ID).state == expected
