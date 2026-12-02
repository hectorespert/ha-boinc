"""Sensors for the BOINC integration."""

from typing import override

from aioboinc import ActiveTaskState, CcStatus, Result, SchedulerState, SuspendReason

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import BoincConfigEntry, BoincCoordinator
from .entity import BoincEntity

PARALLEL_UPDATES = 0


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


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BoincConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the BOINC sensors."""
    async_add_entities([BoincRunningTasksSensor(entry.runtime_data)])


class BoincRunningTasksSensor(BoincEntity, SensorEntity):
    """Number of tasks a BOINC client is computing."""

    _attr_translation_key = "running_tasks"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: BoincCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "running_tasks")

    @property
    @override
    def native_value(self) -> int:
        """Return the number of tasks being computed."""
        data = self.coordinator.data
        return sum(_is_running(result, data.cc_status) for result in data.results)
