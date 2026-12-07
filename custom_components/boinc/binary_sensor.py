"""Binary sensors for the BOINC integration."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import override

from aioboinc import HostInfo, SuspendReason

from homeassistant.components.binary_sensor import (
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import BoincConfigEntry, BoincCoordinator, BoincData
from .entity import BoincEntity, has_gpu

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class BoincBinarySensorEntityDescription(BinarySensorEntityDescription):
    """Describe a BOINC binary sensor."""

    is_on_fn: Callable[[BoincData], bool]
    exists_fn: Callable[[HostInfo], bool] = lambda host_info: True


BINARY_SENSORS: tuple[BoincBinarySensorEntityDescription, ...] = (
    BoincBinarySensorEntityDescription(
        key="suspended",
        translation_key="suspended",
        is_on_fn=lambda data: data.suspend_reason != SuspendReason.NOT_SUSPENDED,
    ),
    BoincBinarySensorEntityDescription(
        key="gpu_suspended",
        translation_key="gpu_suspended",
        is_on_fn=lambda data: data.gpu_suspend_reason != SuspendReason.NOT_SUSPENDED,
        exists_fn=has_gpu,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BoincConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the BOINC binary sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        BoincBinarySensor(coordinator, description)
        for description in BINARY_SENSORS
        if description.exists_fn(coordinator.host_info)
    )


class BoincBinarySensor(BoincEntity, BinarySensorEntity):
    """A binary sensor of a BOINC client."""

    entity_description: BoincBinarySensorEntityDescription

    def __init__(
        self,
        coordinator: BoincCoordinator,
        description: BoincBinarySensorEntityDescription,
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    @override
    def is_on(self) -> bool:
        """Return the state of the binary sensor."""
        return self.entity_description.is_on_fn(self.coordinator.data)
