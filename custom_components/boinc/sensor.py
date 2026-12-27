"""Sensors for the BOINC integration."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import override

from aioboinc import (
    ActiveTaskState,
    CcStatus,
    HostInfo,
    Mode,
    NetworkStatus,
    Result,
    ResultState,
    SchedulerState,
    SuspendReason,
)

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType

from .coordinator import BoincConfigEntry, BoincCoordinator, BoincData, has_gpu
from .entity import BoincEntity

PARALLEL_UPDATES = 0

# The reasons the BOINC client suspends computing for, as
# check_suspend_processing() in client/cs_prefs.cpp of BOINC returns them. The
# others are reasons to suspend the network, or no longer used.
SUSPEND_REASONS: dict[int, str] = {
    SuspendReason.NOT_SUSPENDED: "not_suspended",
    SuspendReason.USER_REQ: "user_request",
    SuspendReason.USER_ACTIVE: "user_active",
    SuspendReason.NO_RECENT_INPUT: "no_recent_input",
    SuspendReason.TIME_OF_DAY: "time_of_day",
    SuspendReason.BATTERIES: "batteries",
    SuspendReason.CPU_USAGE: "cpu_usage",
    SuspendReason.EXCLUSIVE_APP_RUNNING: "exclusive_app_running",
    SuspendReason.BENCHMARKS: "benchmarks",
    SuspendReason.INITIAL_DELAY: "initial_delay",
    SuspendReason.OS: "os",
    # Only on Android
    SuspendReason.BATTERY_CHARGING: "battery_low",
    SuspendReason.BATTERY_CHARGE_WAIT: "battery_charge_wait",
    SuspendReason.BATTERY_OVERHEATED: "battery_overheated",
    SuspendReason.BATTERY_HEAT_WAIT: "battery_heat_wait",
    SuspendReason.NO_GUI_KEEPALIVE: "no_gui_keepalive",
}


# The reasons the BOINC client suspends the network for, as
# check_suspend_network() in client/cs_prefs.cpp of BOINC sets them
NETWORK_SUSPEND_REASONS: dict[int, str] = {
    SuspendReason.NOT_SUSPENDED: "not_suspended",
    SuspendReason.USER_REQ: "user_request",
    SuspendReason.USER_ACTIVE: "user_active",
    SuspendReason.TIME_OF_DAY: "time_of_day",
    SuspendReason.EXCLUSIVE_APP_RUNNING: "exclusive_app_running",
    SuspendReason.NETWORK_QUOTA_EXCEEDED: "network_quota_exceeded",
    SuspendReason.OS: "os",
    # Only on Android
    SuspendReason.WIFI_STATE: "wifi_state",
    SuspendReason.NO_GUI_KEEPALIVE: "no_gui_keepalive",
}

# The modes of the Activity menu of the BOINC Manager. RESTORE is only a
# command, never a mode the client reports.
MODES: dict[int, str] = {
    Mode.ALWAYS: "always",
    Mode.AUTO: "auto",
    Mode.NEVER: "never",
}

# Whether the BOINC client uses the network, as NET_STATUS::network_status() in
# client/net_stats.cpp of BOINC decides it: online when it communicated in the
# last 10 seconds.
NETWORK_STATUSES: dict[int, str] = {
    NetworkStatus.ONLINE: "online",
    NetworkStatus.WANT_CONNECTION: "need_connection",
    NetworkStatus.WANT_DISCONNECT: "no_connection_needed",
    NetworkStatus.LOOKUP_PENDING: "lookup_pending",
}


def _is_running(result: Result, cc_status: CcStatus) -> bool:
    """Return whether a task is running, as the BOINC Manager decides it.

    This follows CSimpleTaskPanel::isRunning() in clientgui/sg_TaskPanel.cpp of
    BOINC. A non-CPU-intensive task can keep executing while computing is
    suspended, and is not counted then.
    """
    if cc_status["task_suspend_reason"] != SuspendReason.NOT_SUSPENDED:
        return False
    if result["suspended_via_gui"] or result["project_suspended_via_gui"]:
        return False
    active_task = result.get("active_task")
    return (
        active_task is not None
        and active_task["scheduler_state"] == SchedulerState.SCHEDULED
        and active_task["active_task_state"] == ActiveTaskState.EXECUTING
    )


def _is_held(result: Result, cc_status: CcStatus) -> bool:
    """Return whether something keeps a task from running.

    This follows the icons of the tasks in CSimpleTaskPanel::UpdateTaskSelectionList()
    in clientgui/sg_TaskPanel.cpp of BOINC: computing is suspended, the task or
    its project is suspended from the GUI, or the task uses a GPU and GPU
    computing is suspended.
    """
    return (
        cc_status["task_suspend_reason"] != SuspendReason.NOT_SUSPENDED
        or result["suspended_via_gui"]
        or result["project_suspended_via_gui"]
        or (
            cc_status["gpu_suspend_reason"] != SuspendReason.NOT_SUSPENDED
            and "GPU" in result.get("resources", "")
        )
    )


def _is_suspended(result: Result, cc_status: CcStatus) -> bool:
    """Return whether a task is downloaded and suspended.

    The BOINC Manager checks whether a task is running first, so a running
    task is never suspended.
    """
    return (
        result["state"] == ResultState.FILES_DOWNLOADED
        and not _is_running(result, cc_status)
        and _is_held(result, cc_status)
    )


def _is_waiting(result: Result, cc_status: CcStatus) -> bool:
    """Return whether a task is downloaded and waits to run.

    These are the tasks the BOINC Manager shows as waiting to run or ready to
    start, and also those waiting for memory or the network, or postponed.
    """
    return (
        result["state"] == ResultState.FILES_DOWNLOADED
        and not _is_running(result, cc_status)
        and not _is_held(result, cc_status)
    )


def _is_ready_to_report(result: Result, cc_status: CcStatus) -> bool:
    """Return whether a task is finished and waits to be reported to its project.

    These are the tasks the BOINC Manager shows as ready to report, following
    result_description() in clientgui/MainDocument.cpp of BOINC: their files are
    uploaded, and the project has not acknowledged the report yet. Tasks that
    ended in an error or were aborted are reported too, but the BOINC Manager
    shows them as such, so they are not counted.
    """
    return (
        result["state"] in (ResultState.FILES_UPLOADED, ResultState.UPLOAD_FAILED)
        and result["ready_to_report"]
        and not result["got_server_ack"]
    )


def _is_compute_error(result: Result, cc_status: CcStatus) -> bool:
    """Return whether a task ended in a computation error.

    These are the tasks the BOINC Manager shows as Computation error, following
    result_description() in clientgui/MainDocument.cpp of BOINC. BOINC reports
    them to their project like finished tasks.
    """
    return result["state"] == ResultState.COMPUTE_ERROR


def _is_aborted(result: Result, cc_status: CcStatus) -> bool:
    """Return whether a task was aborted.

    These are the tasks the BOINC Manager shows as Aborted, following
    result_description() in clientgui/MainDocument.cpp of BOINC: aborted by the
    user or the project, or by the BOINC client, for example because the task
    did not start before its deadline or exceeded a limit. BOINC reports them to
    their project like finished tasks.
    """
    return result["state"] == ResultState.ABORTED


def _count(predicate: Callable[[Result, CcStatus], bool]) -> Callable[[BoincData], int]:
    """Return a function that counts the tasks that match a predicate."""

    def count(data: BoincData) -> int:
        return sum(predicate(result, data.cc_status) for result in data.results)

    return count


@dataclass(frozen=True, kw_only=True)
class BoincSensorEntityDescription(SensorEntityDescription):
    """Describe a BOINC sensor."""

    value_fn: Callable[[BoincData], StateType]
    exists_fn: Callable[[HostInfo], bool] = lambda host_info: True


SENSORS: tuple[BoincSensorEntityDescription, ...] = (
    BoincSensorEntityDescription(
        key="running_tasks",
        translation_key="running_tasks",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_count(_is_running),
    ),
    BoincSensorEntityDescription(
        key="waiting_tasks",
        translation_key="waiting_tasks",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_count(_is_waiting),
    ),
    BoincSensorEntityDescription(
        key="suspended_tasks",
        translation_key="suspended_tasks",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_count(_is_suspended),
    ),
    BoincSensorEntityDescription(
        key="ready_to_report_tasks",
        translation_key="ready_to_report_tasks",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_count(_is_ready_to_report),
    ),
    BoincSensorEntityDescription(
        key="compute_error_tasks",
        translation_key="compute_error_tasks",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_count(_is_compute_error),
    ),
    BoincSensorEntityDescription(
        key="aborted_tasks",
        translation_key="aborted_tasks",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_count(_is_aborted),
    ),
    BoincSensorEntityDescription(
        key="suspend_reason",
        translation_key="suspend_reason",
        device_class=SensorDeviceClass.ENUM,
        options=list(SUSPEND_REASONS.values()),
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: SUSPEND_REASONS.get(data.suspend_reason),
    ),
    BoincSensorEntityDescription(
        key="gpu_suspend_reason",
        translation_key="gpu_suspend_reason",
        device_class=SensorDeviceClass.ENUM,
        options=list(SUSPEND_REASONS.values()),
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: SUSPEND_REASONS.get(data.gpu_suspend_reason),
        exists_fn=has_gpu,
    ),
    BoincSensorEntityDescription(
        key="network_suspend_reason",
        translation_key="network_suspend_reason",
        device_class=SensorDeviceClass.ENUM,
        options=list(NETWORK_SUSPEND_REASONS.values()),
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: NETWORK_SUSPEND_REASONS.get(
            data.cc_status["network_suspend_reason"]
        ),
    ),
    BoincSensorEntityDescription(
        key="computing_mode",
        translation_key="computing_mode",
        device_class=SensorDeviceClass.ENUM,
        options=list(MODES.values()),
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: MODES.get(data.cc_status["task_mode"]),
    ),
    BoincSensorEntityDescription(
        key="gpu_computing_mode",
        translation_key="gpu_computing_mode",
        device_class=SensorDeviceClass.ENUM,
        options=list(MODES.values()),
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: MODES.get(data.cc_status["gpu_mode"]),
        exists_fn=has_gpu,
    ),
    BoincSensorEntityDescription(
        key="network_mode",
        translation_key="network_mode",
        device_class=SensorDeviceClass.ENUM,
        options=list(MODES.values()),
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: MODES.get(data.cc_status["network_mode"]),
    ),
    BoincSensorEntityDescription(
        key="network_status",
        translation_key="network_status",
        device_class=SensorDeviceClass.ENUM,
        options=list(NETWORK_STATUSES.values()),
        entity_category=EntityCategory.DIAGNOSTIC,
        # It goes between online and no_connection_needed from one poll to the
        # next, so it fills the history for little use.
        entity_registry_enabled_default=False,
        value_fn=lambda data: NETWORK_STATUSES.get(data.cc_status["network_status"]),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BoincConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the BOINC sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        BoincSensor(coordinator, description)
        for description in SENSORS
        if description.exists_fn(coordinator.host_info)
    )


class BoincSensor(BoincEntity, SensorEntity):
    """A sensor of a BOINC client."""

    entity_description: BoincSensorEntityDescription

    def __init__(
        self,
        coordinator: BoincCoordinator,
        description: BoincSensorEntityDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    @override
    def native_value(self) -> StateType:
        """Return the state of the sensor."""
        return self.entity_description.value_fn(self.coordinator.data)
