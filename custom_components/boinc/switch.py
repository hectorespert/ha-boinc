"""Switches for the BOINC integration."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, override

from aioboinc import CcStatus, HostInfo, Mode, RPCClient

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import BoincConfigEntry, BoincCoordinator
from .entity import BoincEntity

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class BoincSwitchEntityDescription(SwitchEntityDescription):
    """Describe a BOINC switch that sets a mode of the Activity menu."""

    mode_fn: Callable[[CcStatus], Mode | int]
    set_mode_fn: Callable[[RPCClient, Mode], Awaitable[Any]]
    exists_fn: Callable[[HostInfo], bool] = lambda host_info: True


SWITCHES: tuple[BoincSwitchEntityDescription, ...] = (
    BoincSwitchEntityDescription(
        key="computing",
        translation_key="computing",
        mode_fn=lambda cc_status: cc_status["task_mode"],
        set_mode_fn=lambda client, mode: client.set_run_mode(mode),
    ),
    BoincSwitchEntityDescription(
        key="gpu_computing",
        translation_key="gpu_computing",
        mode_fn=lambda cc_status: cc_status["gpu_mode"],
        set_mode_fn=lambda client, mode: client.set_gpu_mode(mode),
        # The BOINC Manager shows the GPU modes only when the computer has a GPU
        exists_fn=lambda host_info: bool(host_info.get("coprocs")),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BoincConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the BOINC switches."""
    coordinator = entry.runtime_data
    async_add_entities(
        BoincSwitch(coordinator, description)
        for description in SWITCHES
        if description.exists_fn(coordinator.host_info)
    )


class BoincSwitch(BoincEntity, SwitchEntity):
    """Allow or suspend computing, or GPU computing, on a BOINC client.

    This is a mode of the Activity menu of the BOINC Manager: on is "Run based
    on preferences" or "Run always", and off is "Suspend".
    """

    entity_description: BoincSwitchEntityDescription

    def __init__(
        self,
        coordinator: BoincCoordinator,
        description: BoincSwitchEntityDescription,
    ) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    @override
    def is_on(self) -> bool:
        """Return whether the BOINC client may compute."""
        return (
            self.entity_description.mode_fn(self.coordinator.data.cc_status)
            != Mode.NEVER
        )

    @override
    async def async_turn_on(self, **kwargs: Any) -> None:
        """Let the BOINC client compute based on its preferences."""
        await self.coordinator.async_set_mode(
            self.entity_description.set_mode_fn, Mode.AUTO
        )

    @override
    async def async_turn_off(self, **kwargs: Any) -> None:
        """Suspend computing on the BOINC client."""
        await self.coordinator.async_set_mode(
            self.entity_description.set_mode_fn, Mode.NEVER
        )
