"""Base entity for the BOINC integration."""

from typing import TYPE_CHECKING

from aioboinc import HostInfo

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import BoincCoordinator


def has_gpu(host_info: HostInfo) -> bool:
    """Return whether the BOINC client found a GPU.

    The BOINC Manager shows the GPU modes only then.
    """
    return bool(host_info.get("coprocs"))


class BoincEntity(CoordinatorEntity[BoincCoordinator]):
    """Base entity of a BOINC client."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: BoincCoordinator, key: str) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        unique_id = coordinator.config_entry.unique_id
        if TYPE_CHECKING:
            assert unique_id is not None
        self._attr_unique_id = f"{unique_id}_{key}"
        version = coordinator.version
        # The device is the BOINC client, not the computer: p_vendor is the
        # maker of the CPU, so the CPU goes in hw_version instead.
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, unique_id)},
            name=coordinator.host_info["domain_name"],
            manufacturer="BOINC",
            model="BOINC client",
            sw_version=f"{version['major']}.{version['minor']}.{version['release']}",
            hw_version=coordinator.host_info.get("p_model") or None,
        )
