"""Update entity for the BOINC integration."""

from typing import override

from homeassistant.components.update import UpdateEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import BoincConfigEntry, BoincCoordinator
from .entity import BoincEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: BoincConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the BOINC update entity."""
    coordinator = entry.runtime_data
    async_add_entities([BoincUpdate(coordinator)])
    # The BOINC client may take long to answer, so the setup doesn't wait
    entry.async_create_background_task(
        hass,
        coordinator.newer_version.async_refresh(),
        "boinc newer version check",
    )


class BoincUpdate(BoincEntity, UpdateEntity):
    """Tell whether a newer version of the BOINC client is available.

    As "Check for new BOINC version" in the BOINC Manager, it can't install it: the
    user downloads it from the BOINC website.
    """

    _attr_translation_key = "client"
    _attr_title = "BOINC"

    def __init__(self, coordinator: BoincCoordinator) -> None:
        """Initialize the update entity."""
        super().__init__(coordinator, "client")

    @override
    async def async_added_to_hass(self) -> None:
        """Also write the state when a check for a newer version ends."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self.coordinator.newer_version.async_add_listener(
                self._handle_coordinator_update
            )
        )

    @override
    async def async_update(self) -> None:
        """Check for a newer version too, as "Check for updates" asks."""
        await super().async_update()
        await self.coordinator.newer_version.async_request_refresh()

    @property
    @override
    def installed_version(self) -> str:
        """Return the version of the BOINC client."""
        return self.coordinator.sw_version

    @property
    @override
    def latest_version(self) -> str | None:
        """Return the newest version, or None before the first check.

        The BOINC client reports none when the one running is the newest. A
        version found before the client was upgraded may be older than it, and
        Home Assistant then shows no update too.
        """
        if (newer_version := self.coordinator.newer_version.data) is None:
            return None
        return newer_version["newer_version"] or self.installed_version

    @property
    @override
    def release_url(self) -> str | None:
        """Return the download page of the BOINC website."""
        if (newer_version := self.coordinator.newer_version.data) is None:
            return None
        return newer_version["download_url"] or None
